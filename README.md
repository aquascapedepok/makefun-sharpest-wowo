[![make.fun](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![make.fun rank](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/aquascapedepok/makefun-sharpest-wowo/rank.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)
[![make.fun reward](https://make.fun/badge/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3/aquascapedepok/makefun-sharpest-wowo/reward.svg)](https://make.fun/bounty/u-hamsyh-pump-fun-6h-paper-sprint-sharpest-cfe357b3)

# makefun-sharpest-wowo

Pump.fun 6h Paper Sprint: Sharpest Trading Bot Wins — make.fun bounty entry.

Entrypoint: `main.py` (Python 3.13, standard library only, plus the vendored
`vendor/makefun_bot.py` replay shim from the official kit). No build step;
the replay harness drives it over stdin/stdout JSON.

Strategy: adaptive cash-reserve momentum bot. It keeps 90% of the 10 SOL
paper balance in cash and only enters when momentum over 12 slots is at
least +3.0%, the buy-flow ratio is at least 0.65, and virtual SOL
liquidity is at least 8 SOL. Position size scales with signal strength
between 0.10 and 0.40 SOL, at most 4 positions. Exits, in priority
order: -12% stop-loss, +25% take-profit, -10% trailing stop from peak
(only while in profit), 180-slot time stop, momentum decay below -2%.
Per-mint re-entry cooldown is 30 slots after a sell. Fully
deterministic: no randomness, no wall clock, no network, no credentials.

Test evidence: dev set (3 windows) mean net PnL +0.00133 SOL after fees,
2 of 3 windows positive, worst window -0.00003 SOL. Honest caveat: an
untouched holdout (5 windows) averaged -0.00012 SOL with 2 of 5
positive, so this is a free training entry with capped downside, not a
proven edge.
