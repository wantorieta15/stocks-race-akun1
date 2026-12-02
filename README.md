# Stocks Race 24h

[![make.fun](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/c/stocks-race-24h-20261202-0400)
[![Rank](https://make.fun/badge/stocks-race-24h-20261202-0400/walta-exchange/stocks-race-akun1/rank.svg)](https://make.fun/c/stocks-race-24h-20261202-0400)
[![Reward](https://make.fun/badge/stocks-race-24h-20261202-0400/walta-exchange/stocks-race-akun1/reward.svg)](https://make.fun/c/stocks-race-24h-20261202-0400)

Entry for the make.fun bounty "Race a tokenized stock trading bot live for
24 hours" (`stocks-race-24h-20261202-0400`), Akun 1 (@walta-exchange).

A trend-following bot trading the four xStocks (NVDAX, QQQX, SPYX, TSLAX) on
1-minute on-chain bars, $1,000 paper money, long only. It buys the breakout
above the previous 60-bar high while the trailing 30-bar return is
non-negative, pyramids into strength in slices (7.5% + 7.5% + 10% + 5% of
equity, capped at 30% per symbol), takes profit in fifths at +150 and
+300 bps above entry, and trails out in fifths at 100 and 200 bps under the
peak close since entry — the remainder rides the trend to the end of the
window. No new entries in the last 30 minutes. Pure Python standard library;
speaks `agent-fun/bars-replay/v1` on stdin/stdout, deterministic (no clock,
no randomness, no environment reads).

## Backtest (exact replay of the kit harness, dev window, 1,440 bars)

| Window | Net PnL | Trades | Max drawdown | Fees |
|---|---:|---:|---:|---:|
| Full dev (1,440 bars) | **+$6.42** | 22 | 1.08% | $2.31 |
| 6h chunk 1 (bars 0–359) | +$0.09 | 10 | 0.17% | $1.50 |
| 6h chunk 2 (bars 360–719) | +$0.20 | 15 | 0.86% | $1.99 |
| 6h chunk 3 (bars 720–1079) | −$2.16 | 8 | 0.22% | $1.05 |
| 6h chunk 4, out-of-sample (bars 1080–1439) | −$6.70 | 11 | 0.70% | $1.19 |

Per symbol on the full dev window: NVDAX +$4.00, QQQX +$0.69,
SPYX −$0.72, TSLAX +$2.45. No rejected orders. The dev gate (net PnL above
$0) passes on the full window; the last 6 hours are a grinding downtrend
where a long-only trend bot gives back gains — reported honestly, the
full-window result is what the gate reads.

## Run

```sh
python3 main.py
```

The harness runs it as `python3 -P -s /bot/main.py` with
`PYTHONHASHSEED=0`; it reads `hello` / `batch` / `done` JSON lines on stdin
and writes one `reply` per batch on stdout.
