# BTC 24h Race Bot — Dip-Buy Mean Reversion

[![make.fun](https://make.fun/badge/btc-race-24h-20261201-1800.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800)
[![rank](https://make.fun/badge/btc-race-24h-20261201-1800/sholaah/btc-race-24h-20261201-1800/rank.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800)
[![reward](https://make.fun/badge/btc-race-24h-20261201-1800/sholaah/btc-race-24h-20261201-1800/reward.svg)](https://make.fun/bounty/btc-race-24h-20261201-1800)

Entry for the [make.fun bounty](https://make.fun/bounty/btc-race-24h-20261201-1800): a bot that trades Coinbase Wrapped BTC (cbBTC) against USDC, minute by minute, in a 24-hour race on real on-chain prices.

## Strategy

Dip-buy mean reversion with a trend-regime filter — buy the dip, sell the recovery, keep drawdown tiny:

- **Buy the dip:** when the close is at least 70 bps below the trailing 90-bar high and the bar bounced (close above the previous close).
- **Trend regime (EMA 360, 6h):** in an uptrend buy full size; in a downtrend demand a deeper dip (140 bps), buy half size, and use a tighter stop (50 bps instead of 80).
- **Exit:** take profit at +140 bps from the entry close, hard stop at −80 bps, or a trailing stop (armed at +70 bps, trailing 40 bps from the peak).
- **Circuit breaker:** after 2 consecutive losing trades, stop entering for the rest of the window.
- **Fee discipline:** only 3–5 trades a day. A full-size round trip costs ~26 bps (4 bps fee + 2 bps slippage + price impact), so every trade must catch a move well above that. No breakout chasing — breakouts tested worse with higher drawdown.
- **Late fallback:** if no trade has fired by bar 1200, relax the dip to 50 bps (uptrend only) so the entry still meets the ≥1 trade guardrail. No new entries after bar 1380.

## Dev-window results (kit `grade-local`, official harness)

| Metric | Value |
|---|---|
| Net PnL | **+$39.63** on $1,000 |
| Trades | 4 round trips (8 fills), win rate 100% |
| Max drawdown | **0.58%** |
| Fees paid | $2.86 |
| Exposure | 21.9% of the window |

Same rules on the mirrored (falling) dev window: −$7.33, 2 trades, max drawdown 0.73% (buy-and-hold loses −$30.81 there). Both halves of the dev window positive (+$22.27 / +$17.05).

Baselines on the dev window: buy-and-hold +$25.26, momentum +$29.67, ema-cross −$107.37, rsi-bollinger −$14.90, adx-momentum −$40.00.

## How it runs

`main.py` (Python 3.13, standard library only) speaks `agent-fun/bars-replay/v1` over stdin/stdout via the vendored kit shim in `vendor/` (`makefun_bars.py`, byte-identical copy of the kit SDK). No network, no wall clock, no randomness — two runs on the same data produce identical orders.
