"""Smoke test: feed synthetic hello/batch lines, check reply orders."""

import json
import subprocess
import sys

SYMBOLS = ["SOL", "WETH", "RAY"]


def hello():
    return {
        "type": "hello", "protocol": "agent-fun/bars-replay/v1", "seed": "7",
        "symbols": [{"symbol": s, "mint": "So11111111111111111111111111111111111111112",
                     "price_scale": 6, "qty_scale": 6} for s in SYMBOLS],
        "capital": {"quote": "USDC", "quote_scale": 6, "quote_units": "10000000000"},
        "bar_interval": "1h", "first_close_ms": 0,
        "caps": {"max_open_positions": 10, "max_orders_per_bar": 16,
                 "max_weight_bps": 2500, "shorts": False, "leverage": False},
        "fees": {"fee_bps": 10, "slippage_bps": 5, "min_notional_quote_units": "1000000"},
        "latency_bars": 1,
    }


def feed(drift):
    lines = [json.dumps(hello())]
    prices = {s: 100.0 for s in SYMBOLS}
    for seq in range(40):
        bars = []
        for s in SYMBOLS:
            prices[s] *= 1.0 + drift[s]
            p = str(int(prices[s] * 1_000_000))
            bars.append({"symbol": s, "t": seq * 3600000, "o": p, "h": p, "l": p,
                         "c": p, "v": None, "o_depth": ["9000000000000"],
                         "c_depth": ["9000000000000"]})
        lines.append(json.dumps({
            "type": "batch", "seq": seq, "t": seq * 3600000, "bars": bars,
            "fills": [],
            "account": {"cash_quote_units": "10000000000", "positions": [],
                        "equity_quote_units": "10000000000"}}))
    lines.append(json.dumps({"type": "done", "seq": 40, "reason": "end_of_data",
                             "account": {"cash_quote_units": "10000000000",
                                         "positions": [],
                                         "equity_quote_units": "10000000000"}}))
    return "\n".join(lines) + "\n"


def run(drift):
    out = subprocess.run([sys.executable, "main.py"], input=feed(drift),
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    replies = [json.loads(l) for l in out.stdout.splitlines()]
    assert len(replies) == 40, len(replies)
    for i, r in enumerate(replies):
        assert r["type"] == "reply" and r["seq"] == i
        for o in r["orders"]:
            assert o["side"] in ("buy", "sell") and o["symbol"] in SYMBOLS
            assert not o["client_id"].startswith("_")
    return replies, out.stdout


def main():
    up, raw1 = run({"SOL": 0.004, "WETH": 0.003, "RAY": -0.002})
    _, raw2 = run({"SOL": 0.004, "WETH": 0.003, "RAY": -0.002})
    assert raw1 == raw2, "not deterministic"
    buys = [o for r in up for o in r["orders"] if o["side"] == "buy"]
    assert buys, "uptrend produced no buys"
    assert all(o["symbol"] in ("SOL", "WETH") for o in buys), buys
    down, _ = run({"SOL": -0.004, "WETH": -0.003, "RAY": -0.005})
    down_buys = [o for r in down for o in r["orders"] if o["side"] == "buy"]
    big = [o for o in down_buys if int(o["notional_quote_units"]) > 500_000_000]
    assert not big, f"downtrend took big positions: {big}"
    print(f"smoke ok: uptrend buys={len(buys)} downtrend buys={len(down_buys)} "
          f"(all small pace probes), deterministic")


if __name__ == "__main__":
    main()
