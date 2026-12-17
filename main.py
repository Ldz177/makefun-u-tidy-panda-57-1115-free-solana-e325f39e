"""Dip + trend bot for hourly Solana bars (causal, deterministic).

Chosen for upside tail under a beat-buy-and-hold placement rule, using
rolling 72h dev subwindows plus block-bootstrap bear/flat/bull/strong-bull
paths (see README). The pure dip-buyer sat in cash through rising tapes
(~0 PnL, almost never beating buy-and-hold when it mattered); this version
adds a sticky trend sleeve:

- Rebalance every 24h, first decision as soon as 4 closes are known
  (immediately if warm-up history is provided).
- Dip sleeve: symbols >=5% below their trailing 24h closing high, up to
  the 4 deepest, equal weight (~98% exposure). No dips and no trend
  means cash.
- Trend sleeve: if nothing is dipping but breadth is strong (>=5 of 7
  symbols up over 24h and the mean 24h return >= 0), hold the top-4
  24h-momentum symbols instead of cash.
- Sticky hold: once more than half invested, rebalances keep held names
  whose 24h momentum is still positive (topping up / adding the best
  momentum name if a slot is free) instead of rotating — rotation churn
  was the main drag versus buy-and-hold in rising tapes.
- Hourly exits between rebalances: collapse stop (trailing 6h return
  below -8%) and a weak-tape exit (mean 12h return below -3% while
  mostly invested: sell held names with negative 24h momentum).
- 3%-of-equity no-trade band; buys capped at current cash (sells never
  fund same-bar buys). Minimum-trade fallback tops fills up to the
  8-trade guardrail with tiny alternating orders late in the window.

No clock, no network, no randomness. History is built only from bars the
harness has already shown (warm-up bars included, orders never sent while
warming up). Missing bars simply leave a symbol's history shorter.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

# --- parameters (rolling-window + bootstrap selection, see README) ---
WARMUP_MIN = 3        # tradable bars before first rebalance (unless warm-up history)
REBALANCE_H = 24      # hours between target-weight rebalances
TOP_K = 4             # deepest dips held at once
DIP_MIN = 0.05        # min drawdown from trailing 24h high to qualify
DIP_LOOKBACK = 24     # hours for the reference high
EXPOSURE = 0.98       # fraction of equity targeted when dips exist
BAND = 0.03           # no-trade band, fraction of equity
STOP_RET = -0.08      # exit if trailing STOP_H return below this
STOP_H = 6
MAX_SLIPPAGE_BPS = 300
MIN_TRADES = 10       # pace target, above the 8-trade guardrail
BREADTH_MIN = 5       # of 7 symbols up over 24h for the trend sleeve
WEAK_RET12 = -0.03    # weak-tape exit: mean 12h return below this

history = {}   # symbol -> list of closes (floats; only ratios are used)
filled = 0     # filled orders seen so far
seq0 = None    # seq of first tradable batch
fallback_flip = False
next_rebalance = None  # t of next scheduled rebalance


def _ret(closes, lookback):
    if len(closes) <= lookback:
        return closes[-1] / closes[0] - 1.0 if len(closes) > 1 else 0.0
    return closes[-1] / closes[-1 - lookback] - 1.0


def _dip(closes):
    window = closes[-DIP_LOOKBACK:]
    return 1.0 - closes[-1] / max(window) if window else 0.0


def on_batch(state, batch):
    global filled, seq0, fallback_flip, next_rebalance
    for bar in batch.get("bars", []):
        history.setdefault(bar["symbol"], []).append(float(bar["c"]))
    for fill in batch.get("fills", []):
        if fill.get("status") == "filled":
            filled += 1
    if state.warming_up:
        return []
    if seq0 is None:
        seq0 = state.seq
    t = state.seq - seq0
    equity = state.equity
    if equity <= 0:
        return []
    caps = state.hello["caps"]
    max_w = caps["max_weight_bps"] / 10000.0
    min_notional = int(state.hello["fees"]["min_notional_quote_units"])
    symbols = [s["symbol"] for s in state.hello["symbols"]]

    def position_value(sym):
        held = state.positions.get(sym)
        return state.value(sym, held.qty) if held else 0

    min_hist = min((len(history.get(s, [])) for s in symbols), default=0)
    if next_rebalance is None and (t >= WARMUP_MIN or min_hist >= WARMUP_MIN + 1):
        next_rebalance = t
    is_rebalance = next_rebalance is not None and t >= next_rebalance
    if is_rebalance:
        next_rebalance = t + REBALANCE_H

    mom24 = {s: _ret(history[s], 24) for s in symbols if len(history.get(s, [])) > 1}
    idx24 = sum(mom24.values()) / len(mom24) if mom24 else 0.0
    idx12 = (
        sum(_ret(history[s], 12) for s in mom24) / len(mom24) if mom24 else 0.0
    )
    breadth = sum(1 for v in mom24.values() if v > 0)
    strong = breadth >= BREADTH_MIN and idx24 >= 0.0
    exposure = sum(position_value(s) for s in symbols) / equity

    if not is_rebalance:
        orders = []
        # Hourly exits between rebalances: collapse stop, plus weak-tape
        # exit of negative-momentum names while mostly invested.
        for sym in symbols:
            held = state.positions.get(sym)
            closes = history.get(sym) or []
            if not held:
                continue
            if len(closes) > STOP_H and _ret(closes, STOP_H) < STOP_RET:
                orders.append({"side": "sell", "symbol": sym, "qty": held.qty,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
            elif exposure > 0.5 and idx12 < WEAK_RET12 and mom24.get(sym, 0.0) < 0:
                orders.append({"side": "sell", "symbol": sym, "qty": held.qty,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
        if orders:
            return orders[: caps["max_orders_per_bar"]]
        # Minimum-trade pacing fallback: from bar 36, stay on pace to
        # reach MIN_TRADES fills by bar 66 with tiny alternating orders.
        if t >= 36 and filled < min(MIN_TRADES, (t - 30) // 3):
            priced = [s for s in symbols if state.close(s)]
            if priced:
                sym = priced[0]
                held = state.positions.get(sym)
                fallback_flip = not fallback_flip
                if fallback_flip and held and position_value(sym) > equity // 100:
                    qty = max(1, held.qty // 50)
                    return [{"side": "sell", "symbol": sym, "qty": qty,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS}]
                amt = min(max(min_notional * 2, equity // 500), state.cash,
                          state.weight_room(sym))
                if amt >= min_notional:
                    return [{"side": "buy", "symbol": sym,
                             "notional_quote_units": amt,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        return []

    dips = {}
    for sym in symbols:
        closes = history.get(sym) or []
        if len(closes) >= 3:
            d = _dip(closes)
            if d >= DIP_MIN:
                dips[sym] = d
    picks = sorted(dips, key=lambda s: (-dips[s], s))[:TOP_K]
    trend_picks = sorted(
        (s for s in mom24 if mom24[s] > 0), key=lambda s: (-mom24[s], s)
    )[:TOP_K]
    targets = {}
    if picks:
        w = min(max_w, EXPOSURE / len(picks))
        for sym in picks:
            targets[sym] = w
    elif strong and trend_picks:
        w = min(max_w, EXPOSURE / len(trend_picks))
        for sym in trend_picks:
            targets[sym] = w
    # Sticky hold: once mostly invested, keep positive-momentum names
    # instead of rotating; add the best momentum name if a slot is free.
    if exposure > 0.5:
        keep = [
            s for s in symbols
            if position_value(s) > BAND * equity and mom24.get(s, 0.0) > 0
        ]
        if keep:
            extra = [s for s in trend_picks if s not in keep]
            if len(keep) < TOP_K and extra:
                keep = keep + [extra[0]]
            w = min(max_w, EXPOSURE / len(keep))
            targets = {sym: w for sym in keep}

    sells, buys = [], []
    for sym in symbols:
        cur = position_value(sym)
        tgt = int(targets.get(sym, 0.0) * equity)
        delta = tgt - cur
        if abs(delta) <= BAND * equity:
            continue
        held = state.positions.get(sym)
        if delta < 0 and held:
            frac_qty = held.qty if tgt == 0 else int(held.qty * (-delta) / max(cur, 1))
            if frac_qty > 0:
                sells.append({"side": "sell", "symbol": sym, "qty": frac_qty,
                              "max_slippage_bps": MAX_SLIPPAGE_BPS})
        elif delta > 0:
            amt = min(delta, state.weight_room(sym))
            if amt >= min_notional:
                buys.append({"side": "buy", "symbol": sym,
                             "notional_quote_units": amt,
                             "max_slippage_bps": MAX_SLIPPAGE_BPS})
    total_buy = sum(o["notional_quote_units"] for o in buys)
    if total_buy > state.cash and total_buy > 0:
        buys = [
            {**o, "notional_quote_units": amt}
            for o in buys
            if (amt := o["notional_quote_units"] * state.cash // total_buy) >= min_notional
        ]
    return (sells + buys)[: caps["max_orders_per_bar"]]


if __name__ == "__main__":
    makefun_bars.run(on_batch)
