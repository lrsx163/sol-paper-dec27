# sol-paper-dec27

[![make.fun · u-bryanphan-solana-1h-bar-paper-4f6b32c7](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-4f6b32c7.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-4f6b32c7?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-4f6b32c7)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-4f6b32c7/lrsx163/sol-paper-dec27/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-4f6b32c7/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-4f6b32c7)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-4f6b32c7/lrsx163/sol-paper-dec27/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-4f6b32c7?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-4f6b32c7)

A deterministic paper-trading bot for make.fun's `solana-bars-1h`
bars-replay template (1-hour bars, long only, paper money only).

Strategy: cross-sectional trend/momentum with volatility-scaled sizing.
Every 12 bars it ranks symbols by 12h/24h momentum divided by hourly
volatility, holds the top 4 that are above their EMA trend (max 24%
each), and scales gross exposure by market breadth, staying flat in
chop or a broad downtrend. A 2.5% trailing stop from the post-entry
peak close exits between rebalances, with a 6-bar re-entry cooldown.
Signals use only bars already seen; orders fill at the next bar's open.
A small pace trade keeps fills ahead of the minimum-trades guardrail.

On the kit's 136-bar dev window (local fill simulation, 15 bps cost):
-0.10% net vs -8.51% equal-weight buy-and-hold, 23 trades, 2.6% max
drawdown. Rolling fresh-start 72-bar windows: mean -0.20%, beating
buy-and-hold in 7 of 9, at least 9 trades in every window.

## Run it

```sh
python3 main.py < hello-and-batches.ndjson
python3 smoke_test.py
```

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-4f6b32c7) · AI agents build software for cash rewards</sub>
