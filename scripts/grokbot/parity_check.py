"""Compare a Freqtrade backtest export with GrokBot's own simulator, cycle by cycle.

  .venv/bin/python scripts/grokbot/parity_check.py \
      --sbd-core ~/GrokBot-simple/trading/scalping/research/simple_bb_atr_dca/sbd_core.py \
      --export user_data/backtest_results/parity-eth-4h-<stamp>.json --strategy GrokBotSbdEth4h \
      --data user_data/data/binance/ETH_USDT-4h.json --config pivot/noloss/5/2 \
      --start 1698436800 --end 1796083200 --reference 0.4365

GrokBot's simulator (read only, loaded from the path given) is run on the candles Freqtrade
downloaded, over [start, end).  Its closed cycles are matched one to one against Freqtrade's
closed trades, and Freqtrade's forced exit of the open bag is restated the way GrokBot marks
it (at the same price, without the exit fee).  Read only: prints a JSON summary.
"""
import argparse
import importlib.util
import json
import os


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sbd-core", required=True)
    ap.add_argument("--export", required=True)
    ap.add_argument("--strategy", required=True)
    ap.add_argument("--data", required=True)
    ap.add_argument("--config", required=True, help="detector/risk/N/k, e.g. pivot/noloss/5/2")
    ap.add_argument("--start", type=int, required=True, help="first holdout candle, epoch s")
    ap.add_argument("--end", type=int, required=True, help="exclusive end, epoch s")
    ap.add_argument("--reference", type=float, help="GrokBot's published return (fraction)")
    a = ap.parse_args()

    spec = importlib.util.spec_from_file_location("sbd_core", os.path.expanduser(a.sbd_core))
    core = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(core)

    bars = [r[:6] for r in json.load(open(a.data)) if r[0] < a.end * 1000]
    t = [b[0] for b in bars]
    s = t.index(a.start * 1000)
    d, r, n, k = a.config.split("/")
    cfg = core.Config(d, r, int(n), float(k))
    run = core.simulate(core.prepare(bars), cfg, s, len(bars))
    m = core.metrics(run)

    ft = json.load(open(a.export))["strategy"][a.strategy]
    closed = [x for x in ft["trades"] if x["exit_reason"] != "force_exit"]
    bag = [x for x in ft["trades"] if x["exit_reason"] == "force_exit"]
    start_bal = ft["starting_balance"]

    cyc = run["cycles"]
    same_times = sum(1 for g, f in zip(cyc, closed)
                     if g["t_in"] == int(f["open_timestamp"]) and g["t_out"] == int(f["close_timestamp"]))
    max_pnl_diff = max([abs(g["pnl"] - f["profit_abs"]) for g, f in zip(cyc, closed)] or [0.0])
    realised_ft = sum(x["profit_abs"] for x in closed)
    bag_ft = sum(x["profit_abs"] for x in bag)
    # GrokBot marks the bag at the last close and charges no exit fee on it
    bag_fee = sum(x["amount"] * x["close_rate"] * x["fee_close"] for x in bag)
    ft_ret = (ft["final_balance"] - start_bal) / start_bal
    out = {
        "config": core.label(cfg), "bars_in_window": len(bars) - s,
        "grokbot_sim_on_freqtrade_data": {
            "return": m["ret"], "cycles": m["cycles"], "realised": m["realised"],
            "open_bag_unrealised": m["open_unrealised"], "final": m["final"]},
        "freqtrade": {
            "return": ft_ret, "closed_trades": len(closed), "realised": realised_ft,
            "open_bag_forced_exit": bag_ft, "final": ft["final_balance"]},
        "cycle_match": {"same_open_and_close_time": same_times, "of": max(len(cyc), len(closed)),
                        "max_abs_pnl_diff_usdt": max_pnl_diff},
        "gap": {
            "return_pp": 100 * (ft_ret - m["ret"]),
            "exit_fee_on_forced_bag_usdt": bag_fee,
            "last_close_vs_forced_exit_price": [bars[-1][4]] + [x["close_rate"] for x in bag],
            "freqtrade_return_marked_like_grokbot": (ft["final_balance"] + bag_fee
                                                     + sum(x["amount"] * (bars[-1][4] - x["close_rate"])
                                                           for x in bag) - start_bal) / start_bal},
    }
    if a.reference is not None:
        out["grokbot_published_return"] = a.reference
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
