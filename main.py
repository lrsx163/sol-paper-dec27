"""Solana 1H paper bot for agent-fun/bars-replay/v1.

Protocol: read a hello line, then one batch line per bar; answer each
batch with one reply line echoing its seq and carrying orders. Orders
decided on a bar fill at the next bar's open, so every signal here uses
only bars already seen (no lookahead). Paper money only.

Strategy: cross-sectional trend/momentum with volatility-scaled sizing.
Every 12 bars, rank symbols by 12h/24h momentum divided by hourly
volatility, keep the top 4 that are also above their EMA trend, and
scale gross exposure by market breadth (flat in chop / downtrend).
A 2.5% trailing stop from the post-entry peak close exits between
rebalances, with a 6-bar cooldown before re-entry. A small pace trade
keeps the fill count on track for the minimum-trades guardrail.
Deterministic: no clock, no randomness, no environment reads.
"""

import json
import math
import sys

REBALANCE_EVERY = 12
TOP_K = 4
MOM_MIN = 0.002
TRAIL_STOP = 0.025
COOLDOWN_BARS = 6
BAND = 0.05
MAX_WEIGHT = 0.24
BASE_GROSS = 0.25
BREADTH_SCALE = 0.85
MAX_GROSS = 0.97
MIN_ORDER_USD = 120.0
PACE_TARGET = 10


def ema(values, span):
    k = 2.0 / (span + 1)
    out = values[0]
    for v in values[1:]:
        out += k * (v - out)
    return out


def stdev(values):
    if len(values) < 3:
        return 0.01
    mean = sum(values) / len(values)
    return math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.meta = {s["symbol"]: s for s in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.warmup = int(hello.get("warmup_bars", 0))
        self.max_orders = int(hello["caps"]["max_orders_per_bar"])
        self.history = {s: [] for s in self.symbols}
        self.peak = {}
        self.cooldown_until = {s: -1 for s in self.symbols}
        self.fills = 0
        self.counter = 0

    def price(self, symbol, bar):
        return int(bar["c"]) / 10 ** self.meta[symbol]["price_scale"]

    def position_value(self, symbol, qty, last_price):
        return qty / 10 ** self.meta[symbol]["qty_scale"] * last_price

    def signal(self, symbol):
        v = self.history[symbol]
        lb12 = min(12, len(v) - 1)
        lb24 = min(24, len(v) - 1)
        mom12 = v[-1] / v[-1 - lb12] - 1.0
        mom24 = v[-1] / v[-1 - lb24] - 1.0
        rets = [math.log(v[i] / v[i - 1]) for i in range(max(1, len(v) - 24), len(v))]
        vol = max(stdev(rets), 0.003)
        trend = v[-1] / ema(v[-24:], 12) - 1.0
        score = (0.65 * mom12 + 0.35 * mom24) / vol
        return score, mom12, trend, vol

    def on_batch(self, batch):
        seq = int(batch["seq"])
        bars = {b["symbol"]: b for b in batch["bars"]}
        for symbol, bar in bars.items():
            if symbol in self.history:
                self.history[symbol].append(self.price(symbol, bar))
        for fill in batch.get("fills", []):
            if fill.get("status") == "filled":
                self.fills += 1
        account = batch["account"]
        cash = int(account["cash_quote_units"]) / 10 ** self.quote_scale
        equity = int(account["equity_quote_units"]) / 10 ** self.quote_scale
        held = {}
        for pos in account["positions"]:
            symbol = pos["symbol"]
            if symbol in self.history and self.history[symbol]:
                held[symbol] = (int(pos["qty"]),
                                self.position_value(symbol, int(pos["qty"]),
                                                    self.history[symbol][-1]))
        for symbol, (_, value) in held.items():
            if value > 0 and self.history[symbol]:
                last = self.history[symbol][-1]
                self.peak[symbol] = max(self.peak.get(symbol, last), last)
        for symbol in list(self.peak):
            if symbol not in held:
                del self.peak[symbol]

        orders = []
        if seq < self.warmup or equity <= 0:
            return orders
        ready = [s for s in self.symbols if len(self.history[s]) >= 6]
        if len(ready) < 3:
            return orders

        def sell_all(symbol):
            qty = held[symbol][0]
            if qty > 0:
                orders.append({"side": "sell", "symbol": symbol, "qty": str(qty),
                               "max_slippage_bps": 300})
                self.cooldown_until[symbol] = seq + COOLDOWN_BARS
                self.peak.pop(symbol, None)

        # Trailing stops run every bar, not only at rebalances.
        stopped = set()
        for symbol in list(held):
            last = self.history[symbol][-1]
            peak = self.peak.get(symbol, last)
            if peak > 0 and last / peak - 1.0 < -TRAIL_STOP:
                sell_all(symbol)
                stopped.add(symbol)

        if seq % REBALANCE_EVERY == 0 and seq > 0:
            info = {s: self.signal(s) for s in ready}
            eligible = [s for s in ready
                        if info[s][1] > MOM_MIN and info[s][2] > 0
                        and seq > self.cooldown_until[s] and s not in stopped]
            eligible.sort(key=lambda s: -info[s][0])
            eligible = eligible[:TOP_K]
            breadth = sum(1 for s in ready if info[s][1] > 0 and info[s][2] > 0) / len(ready)
            gross = min(MAX_GROSS, BASE_GROSS + BREADTH_SCALE * breadth) if eligible else 0.0
            target = {s: 0.0 for s in self.symbols}
            if eligible:
                weights = {s: max(info[s][0], 0.1) / info[s][3] for s in eligible}
                total_w = sum(weights.values())
                for s in eligible:
                    target[s] = equity * min(MAX_WEIGHT, gross * weights[s] / total_w)
                leftover = equity * gross - sum(target.values())
                for s in eligible:
                    add = min(leftover, equity * MAX_WEIGHT - target[s])
                    if add > 0:
                        target[s] += add
                        leftover -= add
            spendable = cash
            for symbol in self.symbols:
                if symbol in stopped:
                    continue
                current = held.get(symbol, (0, 0.0))[1]
                delta = target[symbol] - current
                if delta < -max(MIN_ORDER_USD, equity * BAND) and current > 0:
                    if target[symbol] <= 0:
                        sell_all(symbol)
                    else:
                        qty = int(held[symbol][0] * (-delta) / current)
                        if qty > 0:
                            orders.append({"side": "sell", "symbol": symbol,
                                           "qty": str(qty), "max_slippage_bps": 300})
                elif delta > max(MIN_ORDER_USD, equity * BAND):
                    spend = min(delta, spendable * 0.98)
                    if spend >= MIN_ORDER_USD:
                        notional = int(spend * 10 ** self.quote_scale)
                        orders.append({"side": "buy", "symbol": symbol,
                                       "notional_quote_units": str(notional),
                                       "max_slippage_bps": 300})
                        spendable -= spend
        elif not orders and seq >= 18 and self.fills < min(PACE_TARGET, 8 * seq // 72 + 1):
            # Pace trade: keep fills ahead of the minimum-trades guardrail
            # even in a flat/chop window, with a small top-ranked probe.
            info = {s: self.signal(s) for s in ready}
            best = max(ready, key=lambda s: info[s][0])
            current = held.get(best, (0, 0.0))[1]
            if current < 300 and cash > 400:
                notional = int(300 * 10 ** self.quote_scale)
                orders.append({"side": "buy", "symbol": best,
                               "notional_quote_units": str(notional),
                               "max_slippage_bps": 300})
            elif current > 200:
                qty = int(held[best][0] * 150.0 / current)
                if qty > 0:
                    orders.append({"side": "sell", "symbol": best, "qty": str(qty),
                                   "max_slippage_bps": 300})
        return orders[: self.max_orders]

    def reply(self, batch):
        orders = []
        for order in self.on_batch(batch):
            self.counter += 1
            orders.append({"side": order["side"], "client_id": f"o{self.counter}",
                           **{k: v for k, v in order.items() if k != "side"}})
        # Keep wire key order side, client_id, symbol, amount, bps.
        wire = []
        for o in orders:
            amount_key = "notional_quote_units" if o["side"] == "buy" else "qty"
            wire.append({"side": o["side"], "client_id": o["client_id"],
                         "symbol": o["symbol"], amount_key: o[amount_key],
                         "max_slippage_bps": o["max_slippage_bps"]})
        return {"type": "reply", "seq": int(batch["seq"]), "orders": wire}


def main():
    bot = None
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch" and bot is not None:
            sys.stdout.write(json.dumps(bot.reply(msg), separators=(",", ":")) + "\n")
            sys.stdout.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()
