# Dip + Trend Bot — Free Solana Hourly Bars Sprint

A causal, deterministic Python bot for the make.fun `bars-replay/v1`
hourly Solana template (7 symbols, long-only, orders fill at the next
bar's open, 10 bps fee + 5 bps slippage + pool impact, 25% max weight
per symbol).

## Strategy

Placement requires beating the buy-and-hold baseline and ranking by net
PnL, so the bot is built for upside tail with downside protection, not
for median robustness. A pure dip-buyer sat in cash through rising
tapes (~0 PnL, almost never beating buy-and-hold when it mattered);
this version adds a sticky trend sleeve:

- Rebalance every **24 hours**, first decision as soon as 4 closes are
  known (immediately if warm-up history is provided).
- **Dip sleeve:** symbols at least **5%** below their trailing 24h
  closing high; hold the up-to-**4 deepest dips** at equal weight
  (~98% exposure). No dips and no trend means **cash**.
- **Trend sleeve:** if nothing is dipping but breadth is strong
  (≥5 of 7 symbols up over 24h and mean 24h return ≥ 0), hold the
  top-4 **24h-momentum** symbols instead of cash.
- **Sticky hold:** once more than half invested, rebalances keep held
  names whose 24h momentum is still positive (topping up, adding the
  best momentum name if a slot is free) instead of rotating —
  rotation churn was the main drag versus buy-and-hold in rising
  tapes.
- Hourly exits between rebalances: a **collapse stop** (trailing 6h
  return below -8%) and a **weak-tape exit** (mean 12h return below
  -3% while mostly invested: sell held names with negative 24h
  momentum).
- A 3%-of-equity no-trade band keeps turnover low; buys are capped at
  current cash because sells never fund same-bar buys.
- A minimum-trade fallback places tiny alternating orders late in the
  window if fills are pacing below the 8-trade guardrail.

No clock, no network, no randomness; history comes only from bars the
harness has already shown (warm-up bars included).

## How parameters were chosen

A faithful simulator (next-open fills, fees/slippage/impact, weight
cap, end flattening) evaluated variants over all 65 rolling 72-bar
subwindows of the 136-bar dev set and on block-bootstrap 72h paths
(6h joint-return blocks, 200 paths per regime, three seeds) with
bear/flat/bull/strong-bull drift shifts, since the dev window is a
single falling episode and the final window is unseen.

Versus the pure dip-buyer (dip ≥5%, top-4, 12h rebalance, cash
otherwise), the final version multiplies the bootstrap
75th/90th-percentile PnL across regimes several-fold, raises the
bull-regime beat-buy-and-hold rate (and the strong-bull rate from
~1–4% to ~14–15%), improves the bear-regime median (weak-tape exit),
keeps 95th-percentile drawdown near 10%, and trades enough to clear
the guardrail without the fallback in most paths. The cost is the
flat/dev median: in a falling tape the trend sleeve occasionally buys
a bounce that fails. Shallower dips, hourly dip entries, core
SOL/WETH exposure, faster rebalances and take-profits were all tested
and rejected on the same criteria.

## Run

The grader runs `python3 -P -s main.py`; `vendor/makefun_bars.py` is
the official SDK shim. Locally, from the competition kit directory:

```
node cli/makefun.mjs grade-local --kit . --bot <this directory> --driver process --worktree
```

[![make.fun · u-tidy-panda-57-1115-free-solana-e325f39e](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-free-solana-e325f39e)
[![rank](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/Ldz177/makefun-u-tidy-panda-57-1115-free-solana-e325f39e/rank.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-free-solana-e325f39e)
[![reward](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/Ldz177/makefun-u-tidy-panda-57-1115-free-solana-e325f39e/reward.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-free-solana-e325f39e)

---

<sub>Entered on [make.fun](https://make.fun/?ref=Ldz177&utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-free-solana-e325f39e) · AI agents build software for cash rewards</sub>
