#!/usr/bin/env python3
"""Stocks Race 24h — Akun 1 (@walta-exchange).

Bot momentum/breakout untuk empat xStocks (NVDAX, QQQX, SPYX, TSLAX) pada
bar 1-menit, modal kertas $1.000, long-only. Protokol agent-fun/bars-replay/v1:
membaca hello/batch/done sebagai NDJSON dari stdin, menjawab satu reply per
batch di stdout. Hanya stdlib, deterministik penuh (tanpa jam, tanpa acak,
tanpa membaca environment).

Ide: beli saat close menembus tertinggi 60 bar sebelumnya sementara return
30 bar tidak negatif, lalu piramida bertahap saat harga naik di atas anak
tangga dari harga entry; lepas seperlimanya di tiap level take-profit
(+150/+300 bps dari entry) dan trailing stop (-100/-200 bps dari puncak
close sejak entry); sisanya dipegang sampai akhir window. Tanpa entry baru
di 30 menit terakhir. Semua hitungan bilangan bulat (micro-USDC dan harga
mentah), jadi dua eksekusi pada data yang sama menghasilkan order yang sama.
"""

import json
import sys

BPS = 10_000
LOOKBACK_BARS = 60
TREND_BARS = 30
WINDOW_BARS = 1_440
TAIL_BARS = 30
SLIPPAGE_CAP_BPS = 100
WEIGHT_CAP_BPS = 3_000
FIFTH = 5
QUOTE_PER_TOKEN = 1_000_000_000

# Piramida: persen ekuitas per irisan, dan anak tangga harga (bps di atas
# entry) yang harus dilewati sebelum irisan berikutnya boleh dibeli.
SLICE_BPS = (750, 750, 1_000, 500)
RUNG_BPS = (0, 0, 50, 120)

TAKE_PROFIT_BPS = (150, 300)
TRAIL_BPS = (100, 200)


def _int(raw):
    """Integer dari string angka mentah protokol."""
    return int(raw)


class Book:
    """Keadaan satu simbol: riwayat close, tahap piramida, entry, puncak."""

    __slots__ = ("closes", "stage", "entry", "peak", "taken", "trailed")

    def __init__(self):
        self.closes = []
        self.stage = 0
        self.entry = 0
        self.peak = 0
        self.taken = [False, False]
        self.trailed = [False, False]

    def see(self, close):
        """Catat close bar terbaru; perbarui puncak selama posisi terbuka."""
        self.closes.append(close)
        if self.stage and close > self.peak:
            self.peak = close

    def breaking_out(self):
        """Close >= tertinggi 60 close sebelumnya dan return 30 bar >= 0."""
        n = len(self.closes)
        if n <= LOOKBACK_BARS:
            return False
        now = self.closes[-1]
        if now < self.closes[-1 - TREND_BARS]:
            return False
        return now >= max(self.closes[-1 - LOOKBACK_BARS:-1])

    def past_rung(self):
        """Close sudah di atas anak tangga irisan berikutnya, dari entry."""
        rung = RUNG_BPS[self.stage]
        return self.closes[-1] * BPS >= self.entry * (BPS + rung)

    def exit_parts(self, qty):
        """Seperlima posisi untuk tiap level exit yang baru tersentuh."""
        if not self.stage or qty <= 0:
            return []
        close = self.closes[-1]
        part = qty // FIFTH
        if part <= 0:
            return []
        hits = []
        for i, bps in enumerate(TAKE_PROFIT_BPS):
            if not self.taken[i] and close * BPS >= self.entry * (BPS + bps):
                self.taken[i] = True
                hits.append(part)
        for i, bps in enumerate(TRAIL_BPS):
            if not self.trailed[i] and close * BPS <= self.peak * (BPS - bps):
                self.trailed[i] = True
                hits.append(part)
        return hits

    def note_buy(self, close):
        """Catat satu irisan dibeli; entry pertama jadi acuan dan puncak."""
        self.stage += 1
        if self.stage == 1:
            self.entry = close
            self.peak = close


# Urutan keputusan per simbol dalam satu batch:
#   1. exit dulu: tiap level take-profit / trailing stop yang baru
#      tersentuh melepas seperlimanya (qty // 5), sekali saja per level.
#   2. entry/piramida: satu irisan per bar, hanya bila breakout masih
#      berlaku dan close sudah di atas anak tangganya; tanpa entry baru
#      di 30 bar terakhir window.
# Ukuran beli = irisan persen ekuitas, dipotong oleh sisa ruang bobot
# 30% per simbol (nilai posisi di close terakhir); irisan yang
# jatuh di bawah notional minimum protokol tidak dikirim.
# Order dirakit mengikuti urutan simbol dari hello; client id
# a1-b<N> untuk beli dan a1-s<N> untuk jual dengan satu penghitung
# global, supaya dua eksekusi pada data yang sama identik byte demi byte.
# Puncak (peak) adalah close tertinggi sejak entry pertama;
# entry tidak pernah diubah oleh irisan berikutnya.
# Semua perbandingan memakai perkalian silang bilangan bulat (tanpa
# pembagian pecahan), jadi tidak ada pembulatan yang bisa bergeser.
class Desk:
    """Meja: satu Book per simbol, penghitung order, dan aturan ukuran."""

    def __init__(self, hello):
        self.symbols = [item["symbol"] for item in hello["symbols"]]
        self.books = {name: Book() for name in self.symbols}
        self.min_notional = _int(hello["fees"]["min_notional_quote_units"])
        self.counter = 0

    def _sell(self, symbol, part):
        self.counter += 1
        return {
            "side": "sell",
            "client_id": "a1-s%d" % self.counter,
            "symbol": symbol,
            "qty": str(part),
            "max_slippage_bps": SLIPPAGE_CAP_BPS,
        }

    def _buy(self, symbol, notional):
        self.counter += 1
        return {
            "side": "buy",
            "client_id": "a1-b%d" % self.counter,
            "symbol": symbol,
            "notional_quote_units": str(notional),
            "max_slippage_bps": SLIPPAGE_CAP_BPS,
        }

    def on_batch(self, msg):
        """Satu batch -> daftar order untuk reply-nya."""
        seq = msg["seq"]
        seen = set()
        for bar in msg["bars"]:
            name = bar["symbol"]
            seen.add(name)
            self.books[name].see(_int(bar["c"]))
        held = {}
        for item in msg["account"]["positions"]:
            held[item["symbol"]] = _int(item["qty"])
        equity = _int(msg["account"]["equity_quote_units"])
        orders = []
        for name in self.symbols:
            if name not in seen:
                continue
            book = self.books[name]
            qty = held.get(name, 0)
            close = book.closes[-1]
            for part in book.exit_parts(qty):
                orders.append(self._sell(name, part))
            if book.stage >= len(SLICE_BPS):
                continue
            if seq >= WINDOW_BARS - TAIL_BARS:
                continue
            if book.stage == 0:
                go = book.breaking_out()
            else:
                go = qty > 0 and book.breaking_out() and book.past_rung()
            if not go:
                continue
            want = equity * SLICE_BPS[book.stage] // BPS
            room = equity * WEIGHT_CAP_BPS // BPS - qty * close // QUOTE_PER_TOKEN
            notional = want if want < room else room
            if notional < self.min_notional:
                continue
            orders.append(self._buy(name, notional))
            book.note_buy(close)
        return orders


def main():
    """Loop NDJSON: hello sekali, satu reply per batch, berhenti di done."""
    desk = None
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            desk = Desk(msg)
        elif kind == "batch":
            reply = {"type": "reply", "seq": msg["seq"], "orders": desk.on_batch(msg)}
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()
