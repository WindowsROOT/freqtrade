"""PASS / FAIL parity verdict: Freqtrade backtest vs GrokBot's own simulator (PR #23).

Standard library only, so it runs under the 2022-base venv and the upstream-base venv alike.

  GROKBOT_FILL_LOG=/tmp/fills-eth-4h.jsonl freqtrade backtesting ... --export trades ...
  python -I scripts/grokbot/parity_verdict.py \
      --sbd-core ~/GrokBot-simple/trading/scalping/research/simple_bb_atr_dca/sbd_core.py \
      --export <backtest export .json or .zip> --strategy GrokBotSbdEth4h \
      --fills /tmp/fills-eth-4h.jsonl --data user_data/data/binance/ETH_USDT-4h.json \
      --config pivot/noloss/5/2 --start 1698436800 --end 1796083200 --reference 0.4365 \
      --label "ETH 4H" --out docs/grokbot/parity-results/oldbase-eth-4h.json

Rule (set by Fable for Kit).  Same holdout, data, fees and slippage.  PASS needs ALL of:
  1. >= 95% of trades match.  A match = same entry candle AND same exit candle, tolerance 0
     (exact candle open timestamp).  The bag still open at the end matches when both engines
     hold a bag opened on the same candle.
  2. Total return within 2.0 percentage points of GrokBot's published number.  The verdict uses
     the RAW Freqtrade return (final balance, open bag force-sold with the exit fee).
  3. Max drawdown within 1.0 percentage point, both engines measured the same way (below).
  4. Every mismatched trade is explained (nothing to explain when there is none).

Definitions, identical for both engines:
  equity[i]     = cash + coins held x close[i], at the close of every holdout candle i.  The open
                  bag is marked to market at the close, no exit fee (GrokBot's own definition).
  max drawdown  = largest peak-to-trough fall of equity[], the first peak being the start balance.
  profit factor = gross profit / gross loss over the trade list.  "closed" uses closed cycles
                  only; "with bag" adds the open bag as one more trade, valued at the last close
                  without an exit fee.  None = no losing trade (the ratio is infinite).
Freqtrade's equity curve is rebuilt from its export (exits) and the strategy's fill log (every
entry order): the 2022 export carries no per-order data.
"""
import argparse
import importlib.util
import io
import json
import os
import zipfile


def load_export(path, strategy):
    if path.endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n
                     and ".meta" not in n]
            data = json.load(io.TextIOWrapper(z.open(names[0]), encoding="utf-8"))
    else:
        data = json.load(open(path))
    return data["strategy"][strategy]


def max_drawdown(equity, start):
    peak, mdd = start, 0.0
    for e in equity:
        peak = max(peak, e)
        mdd = min(mdd, e / peak - 1.0)
    return -mdd


def profit_factor(pnls):
    win = sum(p for p in pnls if p > 0)
    loss = -sum(p for p in pnls if p < 0)
    return (win / loss) if loss > 0 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sbd-core", required=True)
    ap.add_argument("--export", required=True)
    ap.add_argument("--strategy", required=True)
    ap.add_argument("--fills", required=True, help="GROKBOT_FILL_LOG file of the same run")
    ap.add_argument("--data", required=True)
    ap.add_argument("--config", required=True, help="detector/risk/N/k, e.g. pivot/noloss/5/2")
    ap.add_argument("--start", type=int, required=True, help="first holdout candle, epoch s")
    ap.add_argument("--end", type=int, required=True, help="exclusive end, epoch s")
    ap.add_argument("--reference", type=float, required=True,
                    help="GrokBot's published return (fraction)")
    ap.add_argument("--label", default="")
    ap.add_argument("--out", help="also write the JSON summary to this file")
    a = ap.parse_args()

    spec = importlib.util.spec_from_file_location("sbd_core", os.path.expanduser(a.sbd_core))
    core = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(core)

    # ---- GrokBot's simulator on the candles Freqtrade used ----
    bars = [r[:6] for r in json.load(open(a.data)) if r[0] < a.end * 1000]
    t_all = [b[0] for b in bars]
    s = t_all.index(a.start * 1000)
    d, r, n, k = a.config.split("/")
    cfg = core.Config(d, r, int(n), float(k))
    run = core.simulate(core.prepare(bars), cfg, s, len(bars))
    t, close = t_all[s:], [b[4] for b in bars[s:]]
    budget = run["budget"]
    g_eq = run["equity"]
    g_trades = [(c["t_in"], c["t_out"]) for c in run["cycles"]]
    g_pnl = [c["pnl"] for c in run["cycles"]]
    g_tranches = {c["t_in"]: c["tranches"] for c in run["cycles"]}
    g_bag = None
    if run["open_qty"] > 0:
        i = len(run["held"]) - 1
        while i > 0 and run["held"][i - 1]:
            i -= 1
        g_bag = t[i]
        g_trades.append((g_bag, None))

    # ---- Freqtrade ----
    ft = load_export(a.export, a.strategy)
    start_bal = float(ft["starting_balance"])
    fee = None
    f_trades, f_pnl, sells, bag_raw = [], [], [], []
    for x in ft["trades"]:
        t_in, t_out = int(x["open_timestamp"]), int(x["close_timestamp"])
        fee = float(x["fee_open"])
        if x["exit_reason"] == "force_exit":
            f_trades.append((t_in, None))
            bag_raw.append(x)
        else:
            f_trades.append((t_in, t_out))
            f_pnl.append(float(x["profit_abs"]))
            sells.append((t_out, float(x["amount"]) * float(x["close_rate"])
                          * (1.0 - float(x["fee_close"])), t_in))
    fills = [json.loads(line) for line in open(a.fills) if line.strip()]
    by_trade = {}
    for f in fills:
        by_trade.setdefault(f["trade_open_ts"], []).append(f)
    # self-check: the fill log must account for every coin of every exported trade
    fill_gap = max([abs(sum(f["amount"] for f in by_trade.get(int(x["open_timestamp"]), []))
                        - float(x["amount"])) / float(x["amount"]) for x in ft["trades"]] or [0])
    close_of = {int(x["open_timestamp"]): (None if x["exit_reason"] == "force_exit"
                                           else int(x["close_timestamp"])) for x in ft["trades"]}
    f_eq = []
    for ti, c in zip(t, close):
        cash = start_bal
        qty = 0.0
        for f in fills:
            if f["filled_ts"] <= ti:
                cash -= f["amount"] * f["price"] * (1.0 + fee)
                out = close_of[f["trade_open_ts"]]
                if out is None or out > ti:
                    qty += f["amount"]
        cash += sum(p for (ts, p, _) in sells if ts <= ti)
        f_eq.append(cash + qty * c)
    f_bag_marked = sum(f["amount"] * close[-1] - f["amount"] * f["price"] * (1.0 + fee)
                       for f in fills if close_of[f["trade_open_ts"]] is None)

    # ---- comparison ----
    gs, fs = set(g_trades), set(f_trades)
    matched = len(gs & fs)
    total = max(len(g_trades), len(f_trades))
    mismatched = sorted(gs ^ fs, key=lambda z: z[0])
    match_ratio = matched / total if total else 1.0
    tranche_diff = sum(1 for (ti, to) in f_trades
                       if to is not None and ti in g_tranches
                       and g_tranches[ti] != len(by_trade.get(ti, [])))
    g_ret, f_ret_raw = g_eq[-1] / budget - 1.0, float(ft["final_balance"]) / start_bal - 1.0
    f_ret_marked = f_eq[-1] / start_bal - 1.0
    g_mdd, f_mdd = max_drawdown(g_eq, budget), max_drawdown(f_eq, start_bal)
    g_bag_pnl = [run["open_unrealised"]] if run["open_qty"] > 0 else []
    f_bag_pnl = [f_bag_marked] if bag_raw else []

    c1 = match_ratio >= 0.95
    c2 = abs(100 * (f_ret_raw - a.reference)) <= 2.0
    c3 = abs(100 * (f_mdd - g_mdd)) <= 1.0
    c4 = len(mismatched) == 0          # a mismatch needs a written explanation before a PASS
    out = {
        "label": a.label, "config": core.label(cfg), "holdout_candles": len(t),
        "holdout": [a.start, a.end], "fee_per_side_in_freqtrade": fee,
        "trade_count": {"grokbot": len(g_trades), "freqtrade": len(f_trades),
                        "of_which_open_bag": [1 if g_bag else 0, len(bag_raw)]},
        "trade_match": {"matched": matched, "of": total, "ratio": match_ratio,
                        "tolerance": "exact candle (0 ms) on entry and exit",
                        "mismatched": mismatched,
                        "closed_trades_with_different_dca_fill_count": tranche_diff,
                        "max_abs_pnl_diff_usdt": max(
                            [abs(x - y) for x, y in zip(g_pnl, f_pnl)] or [0.0])},
        "total_return": {"grokbot_published": a.reference,
                         "grokbot_sim_on_freqtrade_data": g_ret,
                         "freqtrade_raw": f_ret_raw,
                         "freqtrade_bag_marked_like_grokbot": f_ret_marked,
                         "verdict_uses": "freqtrade_raw vs grokbot_published",
                         "diff_pp_raw": 100 * (f_ret_raw - a.reference),
                         "diff_pp_marked": 100 * (f_ret_marked - a.reference)},
        "max_drawdown_mark_to_market": {"grokbot": g_mdd, "freqtrade": f_mdd,
                                        "diff_pp": 100 * (f_mdd - g_mdd),
                                        "freqtrade_native_closed_trades_only":
                                            ft.get("max_drawdown_account")},
        "profit_factor": {"closed_grokbot": profit_factor(g_pnl),
                          "closed_freqtrade": profit_factor(f_pnl),
                          "with_bag_grokbot": profit_factor(g_pnl + g_bag_pnl),
                          "with_bag_freqtrade": profit_factor(f_pnl + f_bag_pnl),
                          "freqtrade_raw_forced_exit": profit_factor(
                              f_pnl + [float(x["profit_abs"]) for x in bag_raw]),
                          "gross_profit": [sum(p for p in g_pnl if p > 0),
                                           sum(p for p in f_pnl if p > 0)],
                          "bag_marked": [g_bag_pnl, f_bag_pnl]},
        "self_check": {"fill_log_vs_export_amount_max_rel_gap": fill_gap,
                       "equity_curve_max_abs_diff_usdt": max(
                           abs(x - y) for x, y in zip(g_eq, f_eq))},
        "criteria": {"1_trades_match_ge_95pct": c1, "2_return_within_2pp": c2,
                     "3_max_drawdown_within_1pp": c3, "4_mismatches_explained": c4},
        "verdict": "PASS" if (c1 and c2 and c3 and c4 and fill_gap < 1e-6) else "FAIL",
    }
    text = json.dumps(out, indent=1)
    print(text)
    if a.out:
        os.makedirs(os.path.dirname(a.out), exist_ok=True)
        with open(a.out, "w") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    main()
