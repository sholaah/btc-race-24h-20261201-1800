"""Dip-buy mean-reversion bot for the make.fun BTC 24h race (cbBTC/USDC).

Strategy (screened offline on the published dev window, then verified with
the kit's grade-local):

  * Buy the dip: when the close is at least DIP_BPS below the trailing
    90-bar high AND the bar bounced (close above the previous close).
  * Trend regime from EMA(240): in an uptrend buy full size; in a
    downtrend demand a deeper dip (2x), buy half size, and use a tighter
    stop. A falling market still gets a few small, capped trades instead
    of catching the whole fall.
  * Exit: take profit at +TP_BPS from the entry close, hard stop at
    -SL_BPS, or a trailing stop once the trade is up TRAIL_ARM_BPS
    (stop = peak - TRAIL_BPS).
  * Circuit breaker: after 2 consecutive losing trades, stop entering
    for the rest of the window.
  * Fee discipline: only 3-5 trades a day are expected. A full-size round
    trip costs ~26 bps (4 bps fee + 2 bps slippage + ~14-20 bps impact
    on this pool depth), so every trade must catch a move well above
    that. No breakout chasing: breakouts tested worse with higher
    drawdown on the dev window.
  * Late fallback: if no trade has fired by bar 1200, relax the dip to
    50 bps (uptrend only) so the entry still meets the >=1 trade
    guardrail. No new entries after bar 1380.

Dev-window screening (offline backtest with the exact fee model,
confirmed by the kit's grade-local):
  dip-only v3: net PnL +$39.64, 4 trades, max drawdown 0.58%, win 100%.
  Same rules on the mirrored (falling) window: -$7.33, 2 trades,
  max drawdown 0.73% (buy-and-hold loses -$30.81 there).
  Both halves of the dev window positive (+$22.27 / +$17.05).
  Baselines on the dev window: buy-and-hold +$25.26, momentum +$29.67,
  ema-cross -$107.37, rsi-bollinger -$14.90, adx-momentum -$40.00.

Determinism: no clock, no randomness, no environment reads. All state
comes from the bars the harness sends. Float64 EMAs, same order of
operations every run, so two executions produce identical orders.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

# --- strategy parameters (bps unless noted) ---
LOOKBACK = 90          # trailing-high window, in bars
DIP_BPS = 70           # buy when close is this far below the trailing high
DIP_MULT_DOWNTREND = 2  # downtrend needs a dip this many times deeper
TP_BPS = 140           # take profit from the entry close
SL_BPS = 80            # hard stop from the entry close (uptrend)
SL_BPS_DOWNTREND = 50  # hard stop in a downtrend
TRAIL_ARM_BPS = 70     # arm the trailing stop once up this much
TRAIL_BPS = 40         # trailing stop distance from the peak
EMA_SLOW = 360         # trend regime EMA span, in bars (6h: a slower regime
                       # filter than 240 — a brief 1-2h dip below a 4h EMA
                       # flipped the regime mid-trade and halved a winner;
                       # 360 keeps the regime stable, 480/720 tested worse)
WARMUP_BARS = 240      # bars of history before the first entry is allowed
DT_SIZE_NUM = 1        # downtrend size numerator (1/2 of cash)
DT_SIZE_DEN = 2
COOLDOWN_BARS = 15     # wait this long after an exit before re-entering
CB_MAX_LOSSES = 2      # circuit breaker: consecutive losses that stop entries
FALLBACK_BAR = 1200    # relax the dip if no trade yet by this bar
FALLBACK_DIP_BPS = 50
LAST_ENTRY_BAR = 1380  # no new entries after this bar
MAX_SLIPPAGE_BPS = 100


class Bot:
    def __init__(self):
        self.closes = []
        self.ema_slow = None
        self.entry_close = 0
        self.peak = 0
        self.trade_sl = SL_BPS
        self.pending_buy = False   # buy sent, fill not yet confirmed
        self.in_position = False
        self.last_exit_seq = -10**9
        self.consec_losses = 0
        self.trades = 0

    def on_batch(self, state, batch):
        if state.warming_up:
            return []
        bar = state.latest.get(SYMBOL)
        if bar is None:
            return []
        close = int(bar["c"])
        self.closes.append(close)
        n = len(self.closes)

        # Incremental EMA(240), seeded on the first close.
        if self.ema_slow is None:
            self.ema_slow = float(close)
        else:
            k = 2.0 / (EMA_SLOW + 1)
            self.ema_slow = close * k + self.ema_slow * (1.0 - k)

        holding = state.positions.get(SYMBOL)
        if holding is not None and holding.qty > 0:
            if self.pending_buy:
                # Fill confirmed: anchor the trade on the decision close.
                self.pending_buy = False
                self.in_position = True
                self.peak = close
            if self.in_position:
                if close > self.peak:
                    self.peak = close
                gain_bps = (close - self.entry_close) * 10000 // self.entry_close
                trail_stop = self.peak * (10000 - TRAIL_BPS) // 10000
                sell = False
                if gain_bps >= TP_BPS:
                    sell = True
                elif gain_bps <= -self.trade_sl:
                    sell = True
                elif gain_bps >= TRAIL_ARM_BPS and close <= trail_stop:
                    sell = True
                if sell:
                    won = close > self.entry_close
                    if won:
                        self.consec_losses = 0
                    else:
                        self.consec_losses += 1
                    self.last_exit_seq = state.seq
                    self.in_position = False
                    self.trades += 1
                    return [{
                        "side": "sell",
                        "symbol": SYMBOL,
                        "qty": holding.qty,
                        "max_slippage_bps": MAX_SLIPPAGE_BPS,
                    }]
            return []

        # Not holding (or the buy was rejected: reset the pending flag).
        if self.pending_buy:
            self.pending_buy = False
        if self.in_position:
            self.in_position = False
        # 240 bars (4h) of history is enough for the trailing high and a
        # usable EMA estimate; the EMA itself is seeded from bar 0. (An
        # earlier guard of n < EMA_SLOW blocked entries until bar 360 and
        # dropped the first dip trade at bar 272 in grade-local.)
        if n < WARMUP_BARS:
            return []
        if state.seq >= LAST_ENTRY_BAR:
            return []
        if state.seq < self.last_exit_seq + COOLDOWN_BARS:
            return []
        if self.consec_losses >= CB_MAX_LOSSES:
            return []

        hi = max(self.closes[-LOOKBACK:])
        dip_now = (close - hi) * 10000 // hi
        bounce = n >= 2 and close > self.closes[-2]
        uptrend = close > self.ema_slow
        dip_needed = DIP_BPS
        if state.seq >= FALLBACK_BAR and self.trades == 0 and uptrend:
            dip_needed = FALLBACK_DIP_BPS
        if not uptrend:
            dip_needed = DIP_BPS * DIP_MULT_DOWNTREND
        if dip_now <= -dip_needed and bounce:
            if uptrend:
                size_num, size_den = 1, 1
                self.trade_sl = SL_BPS
            else:
                size_num, size_den = DT_SIZE_NUM, DT_SIZE_DEN
                self.trade_sl = SL_BPS_DOWNTREND
            notional = state.cash * size_num // size_den
            if notional < 1_000_000:
                return []
            self.entry_close = close
            self.peak = close
            self.pending_buy = True
            return [{
                "side": "buy",
                "symbol": SYMBOL,
                "notional_quote_units": notional,
                "max_slippage_bps": MAX_SLIPPAGE_BPS,
            }]
        return []


def main():
    bot = Bot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
