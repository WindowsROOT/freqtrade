"""Family D parity: Freqtrade port vs GrokBot's own implementation, on GrokBot's locked data.

Four checks, written to ``--out`` as JSON (and summarised on stdout):

1. SIGNALS, bar by bar.  For every symbol and every registered grid member the port's signal
   column (computed by the Freqtrade strategy on the Freqtrade data files) is compared with
   GrokBot ``bot_d.SymbolSignals`` on every 4h bar before the holdout: long bars, short bars,
   mismatching bars.  The ATR stop and the stop filter (entry eligibility) are compared too.
2. NO LOOK-AHEAD.  Prefix invariance: signals and stops computed on the data cut at bar ``i``
   equal the full-data values up to ``i``, at random cuts, core functions and the strategy's
   ``populate_*`` path.
3. TRADES.  A Freqtrade backtest of every member x stop setup against the GrokBot engine
   (unmodified ``engine.py`` + ``bot_d.BotD``), 2024-01-01 -> 2026-02-01.  A trade matches when
   symbol, side, entry candle, exit candle and exit reason are all equal (tolerance 0).
   Reference A (the verdict): the GrokBot engine run ONE SYMBOL AT A TIME, so that only the
   strategy rules are compared.  Reference B (reported): the registered ten-coin portfolio
   run, whose daily-risk-budget refusals the port does not reproduce.
4. WARM-UP sensitivity (information): how many signal bars change when the indicators start
   600 candles before the bar instead of at the first bar of the dataset.

Run from the worktree root with the upstream venv:

    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD python -B scripts/grokbot/famd_parity.py \
        --ref user_data/grokbot_ref/trading/swing \
        --locked-data ~/GrokBot-swingD/trading/swing/data \
        --ft-data user_data/data/grokbot_famd \
        --out docs/grokbot/parity-results/famd-parity.json

``--ref`` is a read-only snapshot of GrokBot ``trading/swing`` at commit 17e6087
(``git archive``); nothing is written into it (bytecode is disabled).  Backtest only: no keys,
no orders.
"""
import argparse
import io
import json
import os
import random
import subprocess
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path

sys.dont_write_bytecode = True

STEP_MS = 4 * 3600 * 1000
SETUPS = ("F", "D")
STOP_REASONS_FT = {"stop_loss": "stop", "trailing_stop_loss": "stop", "force_exit": "window_end",
                   "liquidation": "liquidated"}


def symbol_of(pair):
    return pair.split("/")[0] + "USDT"


def pair_of(symbol):
    return "%s/USDT:USDT" % symbol[:-4]


def member_label(m):
    if m["rule"] == "swing":
        return "swing%d" % m["length"]
    if m["rule"] == "internal":
        return "internal+conf" if m["confluence"] else "internal"
    return m["rule"]


def pct(a, b):
    return 100.0 * a / b if b else 100.0


# --------------------------------------------------------------------------- 1. signals
def signal_parity(ref, data, frames, strategies, grid, holdout_ms):
    rows, stop_rows = [], []
    for s in data.symbols:
        bars = [b for b in data.series(s, "4h") if b.ts < holdout_ms]
        ref_sig = ref["bot_d"].SymbolSignals(bars)
        df = frames[s]
        ts = [int(t.timestamp() * 1000) for t in df["date"]]
        if ts != [b.ts for b in bars]:
            raise SystemExit("%s: Freqtrade candles are not the locked bars" % s)
        for k, m in enumerate(grid):
            a = ref_sig.signals(m)
            out = strategies[(k, "F")].populate_indicators(df.copy(), {"pair": pair_of(s)})
            b = [int(x) for x in out["famd_signal"]]
            rows.append({
                "symbol": s, "member": k, "label": member_label(m), "bars": len(a),
                "ref_long": sum(1 for x in a if x == 1), "ref_short": sum(1 for x in a if x == -1),
                "ft_long": sum(1 for x in b if x == 1), "ft_short": sum(1 for x in b if x == -1),
                "mismatch_bars": sum(1 for x, y in zip(a, b) if x != y),
                "mismatch_long": sum(1 for x, y in zip(a, b) if (x == 1) != (y == 1)),
                "mismatch_short": sum(1 for x, y in zip(a, b) if (x == -1) != (y == -1)),
            })
            if k == 0:
                # stop and stop filter, every bar: stops.py on the reference bars
                st, cfg = ref["stops"], ref["stops"].StopConfig.from_prereg("fixed")
                bad = n = 0
                for i, bar in enumerate(bars):
                    atr = st.atr(bars[max(0, i - cfg.atr_period):i + 1], cfg.atr_period)
                    for side, col in (("long", "famd_stop_long"), ("short", "famd_stop_short")):
                        want = None
                        if atr is not None and atr > 0:
                            stop = st.initial_stop(side, bar.close, atr, cfg.sl_atr_mult)
                            if stop > 0 and st.stop_filter(bar.close, stop, cfg) is None:
                                want = stop
                        got = out[col].iloc[i]
                        got = None if got != got else float(got)
                        n += 1
                        bad += want != got
                stop_rows.append({"symbol": s, "values": n, "mismatch": bad})
    return rows, stop_rows


# --------------------------------------------------------------------------- 2. look-ahead
def lookahead_check(core, frames, strategies, grid, cuts_per_series, seed):
    rng = random.Random(seed)
    checked = failed = 0
    detail = []
    for s, df in frames.items():
        o, h, low, c = (df[x].tolist() for x in ("open", "high", "low", "close"))
        n = len(c)
        full_atr = core.atr_series(h, low, c)
        for k, m in enumerate(grid):
            full = core.member_signals(o, h, low, c, m)
            bad = 0
            cuts = sorted(rng.sample(range(260, n), cuts_per_series))
            for cut in cuts:
                part = core.member_signals(o[:cut], h[:cut], low[:cut], c[:cut], m)
                checked += cut
                bad += sum(1 for x, y in zip(part, full[:cut]) if x != y)
                if k == 0:
                    pa = core.atr_series(h[:cut], low[:cut], c[:cut])
                    checked += cut
                    bad += sum(1 for x, y in zip(pa, full_atr[:cut]) if x != y)
            failed += bad
            detail.append({"symbol": s, "member": k, "cuts": len(cuts), "mismatch": bad})
    # the strategy path: populate_indicators + populate_entry_trend on a truncated dataframe
    strat_checked = strat_failed = 0
    cols = ["famd_signal", "famd_atr", "famd_stop_long", "famd_stop_short", "enter_long", "enter_short"]
    for s, df in frames.items():
        for k in range(len(grid)):
            strat = strategies[(k, "F")]
            meta = {"pair": pair_of(s)}
            full = strat.populate_entry_trend(strat.populate_indicators(df.copy(), meta), meta)
            for cut in sorted(rng.sample(range(2400, len(df)), 3)):
                part = strat.populate_entry_trend(
                    strat.populate_indicators(df.iloc[:cut].copy(), meta), meta)
                for col in cols:
                    a = part[col].iloc[-200:].fillna(-9e99).tolist() if col in part else []
                    b = full[col].iloc[cut - 200:cut].fillna(-9e99).tolist() if col in full else []
                    strat_checked += len(a)
                    strat_failed += sum(1 for x, y in zip(a, b) if x != y) + abs(len(a) - len(b))
            strat.populate_indicators(df.copy(), meta)
    return {"core": {"values_checked": checked, "mismatch": failed, "per_series": detail,
                     "cuts_per_series": cuts_per_series, "seed": seed},
            "strategy": {"values_checked": strat_checked, "mismatch": strat_failed}}


def warmup_sensitivity(core, frames, grid, warmup=600):
    """Signals computed from a window that starts ``warmup`` bars before the first compared bar
    vs the full history, on the bars from 2024-06-01 on."""
    rows = []
    for k, m in enumerate(grid):
        bars = diff = sig = 0
        for s, df in frames.items():
            o, h, low, c = (df[x].tolist() for x in ("open", "high", "low", "close"))
            ts = [int(t.timestamp() * 1000) for t in df["date"]]
            first = next(i for i, t in enumerate(ts) if t >= 1717200000000)
            start = max(0, first - warmup)
            full = core.member_signals(o, h, low, c, m)[first:]
            part = core.member_signals(o[start:], h[start:], low[start:], c[start:], m)[first - start:]
            bars += len(full)
            sig += sum(1 for x in full if x)
            diff += sum(1 for x, y in zip(full, part) if x != y)
        rows.append({"member": k, "label": member_label(m), "bars": bars, "signal_bars": sig,
                     "changed_bars": diff})
    return rows


# --------------------------------------------------------------------------- 3. trades
def run_freqtrade(args, classes, out_dir, timerange=None, trade_start=None):
    """One ``freqtrade backtesting`` process (never ``trade``); returns {class: result}."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for f in out_dir.glob("backtest-result-*"):
        f.unlink()
    configs = ["-c", args.config]
    if trade_start is not None:
        override = out_dir / "override.json"
        with open(override, "w") as fh:
            json.dump({"grokbot_famd": {"full_history": True, "trade_start": trade_start}}, fh)
        configs += ["-c", str(override)]
    cmd = [sys.executable, "-B", "-m", "freqtrade", "backtesting", "--userdir", "user_data"] + configs + [
        "--datadir", args.ft_data, "--strategy-path", "user_data/strategies",
        "--strategy-list"] + classes + ["-i", "4h", "--timerange", timerange or args.timerange,
                                        "--export", "trades", "--backtest-directory", str(out_dir),
                                        "--cache", "none"]
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=os.getcwd())
    log = out_dir / "backtest.log"
    with open(log, "w") as fh:
        rc = subprocess.call(cmd, stdout=fh, stderr=subprocess.STDOUT, env=env)
    if rc != 0:
        raise SystemExit("freqtrade backtesting failed (see %s)" % log)
    zips = sorted(out_dir.glob("backtest-result-*.zip"))
    with zipfile.ZipFile(zips[-1]) as z:
        name = [n for n in z.namelist() if n.endswith(".json") and "_config" not in n
                and "market_change" not in n][0]
        return json.load(io.TextIOWrapper(z.open(name), "utf-8"))["strategy"]


def registered_folds(args, fam, prereg, slip, ref, data, grid):
    """Reference C: the PUBLISHED walk-forward artifacts (results/bot_d_<setup>_wf.json), fold
    by fold.  Each fold is its own Freqtrade backtest of the member the study selected for it:
    indicators from 2023-01-01, entries from the fold start, data ending with the fold."""
    out = []
    for st in SETUPS:
        path = os.path.join(os.path.expanduser(args.results), "bot_d_%s_wf.json" % st)
        with open(path) as fh:
            wf = json.load(fh)
        folds = []
        equity = wf["initial_equity"]
        for fold in wf["per_fold"]:
            k = fold["grid_index"]
            start = _iso_ms(fold["oos_start"])
            end = _iso_ms(fold["oos_end"])
            name = fam.FAMD_CLASSES[(k, st)]
            res = run_freqtrade(args, [name], Path(args.bt_dir) / "folds",
                                timerange="%d-%d" % (prereg.WARMUP_START_MS // 1000, (end - STEP_MS) // 1000),
                                trade_start=fold["oos_start"])
            ft = [t for t in ft_trades(res[name]) if t["entry_bar"] >= start]
            gb = gb_trades([t for t in wf["trades"] if t["fold"] == fold["fold"]])
            c = compare(ft, gb, end - STEP_MS, slip)
            mm = c.pop("mismatches")
            # Re-run the fold on the unmodified engine (equity carried from fold to fold, as
            # harness.walk_forward does): it must reproduce the published trades, and it tells
            # which entries the engine refused.
            strat = ref["bot_d"].BotD(grid[k], data, st)
            raw = ref["engine"].Engine(data, strat, ref["costs"].BASELINE,
                                       ref["engine"].EngineConfig()).run(start, end, equity)
            equity = raw["final_equity"]
            key = lambda t: (t["symbol"], t["entry_bar"], t["exit_bar"], t["side"], t["reason"])  # noqa: E731
            rerun_equal = sorted(map(key, gb_trades(raw["trades"]))) == sorted(map(key, gb))
            filled = {(t["symbol"], t["entry_time"]) for t in raw["trades"]}
            refused = {(s_, now) for now, s_, act in raw["action_log"]
                       if act.startswith("Entry(") and (s_, now) not in filled}
            direct = sum(1 for m in mm if m["kind"] == "only_freqtrade"
                         and (m["symbol"], m["entry_bar"]) in refused)
            c.update({"engine_rerun_reproduces_published": rerun_equal,
                      "engine_refused_entries": len(refused),
                      "only_freqtrade_refused_by_engine": direct})
            c.update({"fold": fold["fold"], "member": k, "strategy": name, "oos_start": fold["oos_start"],
                      "oos_end": fold["oos_end"],
                      "only_freqtrade": sum(1 for m in mm if m["kind"] == "only_freqtrade"),
                      "only_grokbot": sum(1 for m in mm if m["kind"] == "only_grokbot"),
                      "last_candle_entries": sum(1 for m in mm if m.get("explanation")),
                      "exit_differs": sum(1 for m in mm if m["kind"] == "differs")})
            c.pop("prices")
            folds.append(c)
        out.append({"setup": st, "artifact": os.path.basename(path), "published_trades": len(wf["trades"]),
                    "published_rejections": wf["rejections"], "folds": folds,
                    "freqtrade_trades": sum(f["freqtrade_trades"] for f in folds),
                    "matched": sum(f["matched"] for f in folds),
                    "union": sum(f["union"] for f in folds),
                    "match_pct": pct(sum(f["matched"] for f in folds), sum(f["union"] for f in folds)),
                    "published_matched_pct": pct(sum(f["matched"] for f in folds), len(wf["trades"]))})
    return out


def _iso_ms(text):
    return int(datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp() * 1000)


def ft_trades(result):
    out = []
    for t in result["trades"]:
        out.append({
            "symbol": symbol_of(t["pair"]), "side": "short" if t["is_short"] else "long",
            "entry_bar": int(t["open_timestamp"]), "exit_bar": int(t["close_timestamp"]),
            "reason": STOP_REASONS_FT.get(t["exit_reason"], t["exit_reason"]),
            "raw_reason": t["exit_reason"], "entry_price": t["open_rate"],
            "exit_price": t["close_rate"], "stop_initial": t.get("initial_stop_loss_abs"),
            "stop_final": t.get("stop_loss_abs"), "pnl": t.get("profit_abs"),
        })
    return out


def gb_trades(trades):
    out = []
    for t in trades:
        at_close = t["exit_reason"] in ("stop", "take_profit", "window_end")
        out.append({
            "symbol": t["symbol"], "side": t["side"], "entry_bar": int(t["entry_time"]),
            "exit_bar": int(t["exit_time"]) - (STEP_MS if at_close else 0),
            "reason": t["exit_reason"], "entry_price": t["entry_price"],
            "exit_price": t["exit_price"], "stop_initial": t["stop_initial"],
            "stop_final": t["stop_final"], "pnl": t["net_pnl"],
        })
    return out


def gb_run(ref, data, member, setup, symbols=None):
    """One unmodified GrokBot engine run over the non-holdout tradable window."""
    pr = ref["prereg"]
    strat = ref["bot_d"].BotD(member, data, setup)
    eng = ref["engine"].Engine(data, strat, ref["costs"].BASELINE, ref["engine"].EngineConfig(),
                               symbols=symbols)
    raw = eng.run(pr.TRADE_START_MS, pr.HOLDOUT_START_MS)
    sent = [(now, s) for now, s, act in raw["action_log"] if act.startswith("Entry(")]
    filled = {(t["symbol"], t["entry_time"]) for t in raw["trades"]}
    refused = [{"symbol": s, "entry_bar": now} for now, s in sent if (s, now) not in filled]
    return {"trades": gb_trades(raw["trades"]), "rejections": dict(raw["rejections"]),
            "refused_entries": refused, "kill_switch_days": raw["risk_audit"]["kill_switch_days"],
            "signals_blocked": strat.counts["signals_blocked"], "skipped": strat.skipped}


def compare(ft, gb, last_bar, slip):
    """Trade-by-trade comparison; key = (symbol, entry candle)."""
    a = {(t["symbol"], t["entry_bar"]): t for t in ft}
    b = {(t["symbol"], t["entry_bar"]): t for t in gb}
    if len(a) != len(ft) or len(b) != len(gb):
        raise SystemExit("two trades of one symbol entered on the same candle")
    matched, mismatches = 0, []
    by_reason = {}
    stop_kind_diff = 0
    for key in sorted(set(a) | set(b), key=lambda k: (k[1], k[0])):
        x, y = a.get(key), b.get(key)
        if x is None or y is None:
            only = "grokbot" if x is None else "freqtrade"
            t = y if x is None else x
            m = {"symbol": key[0], "entry_bar": key[1], "kind": "only_" + only,
                 "side": t["side"], "exit_bar": t["exit_bar"], "reason": t["reason"]}
            if x is None and key[1] == last_bar:
                m["explanation"] = (
                    "GrokBot entered at the open of the LAST candle of the window and closed it at "
                    "that candle's close (window_end). Freqtrade's backtester never opens a trade "
                    "on the last candle of its data. Engine edge at the window end, not a signal "
                    "or rule difference; the port's entry signal on the previous candle is present.")
            mismatches.append(m)
            continue
        diffs = [f for f in ("side", "exit_bar", "reason") if x[f] != y[f]]
        if diffs:
            mismatches.append({"symbol": key[0], "entry_bar": key[1], "kind": "differs",
                               "fields": diffs, "freqtrade": {f: x[f] for f in diffs},
                               "grokbot": {f: y[f] for f in diffs}})
            continue
        matched += 1
        d = 1 if x["side"] == "long" else -1
        r = by_reason.setdefault(x["reason"], {"trades": 0, "entry_max_rel": 0.0,
                                               "exit_max_rel": 0.0, "exit_over_5bps": 0})
        r["trades"] += 1
        # GrokBot fills carry 2 bps slippage against the trade, Freqtrade's do not (it is in the fee)
        r["entry_max_rel"] = max(r["entry_max_rel"],
                                 abs(x["entry_price"] * (1 + d * slip) / y["entry_price"] - 1))
        rel = abs(x["exit_price"] * (1 - d * slip) / y["exit_price"] - 1)
        r["exit_max_rel"] = max(r["exit_max_rel"], rel)
        r["exit_over_5bps"] += rel > 5e-4
        if x["reason"] == "stop":
            trailing_ft = x["raw_reason"] == "trailing_stop_loss"
            stop_kind_diff += trailing_ft != (y["stop_final"] != y["stop_initial"])
    price = {"by_reason": dict(sorted(by_reason.items())), "stop_kind_diff": stop_kind_diff}
    total = len(set(a) | set(b))
    return {"freqtrade_trades": len(ft), "grokbot_trades": len(gb), "union": total,
            "matched": matched, "match_pct": pct(matched, total), "mismatches": mismatches,
            "prices": price}


def reason_mix(trades):
    out = {}
    for t in trades:
        out[t["reason"]] = out.get(t["reason"], 0) + 1
    return dict(sorted(out.items()))


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", required=True, help="snapshot of GrokBot trading/swing (read only)")
    ap.add_argument("--locked-data", required=True, help="GrokBot trading/swing/data (read only)")
    ap.add_argument("--ft-data", default="user_data/data/grokbot_famd")
    ap.add_argument("--config", default="user_data/config.grokbot.famd-parity.json")
    ap.add_argument("--timerange", default="20230101-20260201")
    ap.add_argument("--bt-dir", default="user_data/backtest_results/famd")
    ap.add_argument("--out", required=True)
    ap.add_argument("--cuts", type=int, default=12, help="look-ahead cuts per symbol and member")
    ap.add_argument("--seed", type=int, default=20261225)
    ap.add_argument("--results", default="~/GrokBot-swingD/trading/swing/results",
                    help="GrokBot published artifacts (read only), for reference C")
    ap.add_argument("--skip-trades", action="store_true")
    args = ap.parse_args()

    ref_dir = os.path.abspath(os.path.expanduser(args.ref))
    sys.path.insert(0, ref_dir)
    sys.path.insert(0, os.path.abspath("user_data/strategies"))
    import bot_d  # noqa: E402
    import costs  # noqa: E402
    import dataset  # noqa: E402
    import engine  # noqa: E402
    import prereg  # noqa: E402
    import prereg_d  # noqa: E402
    import stops  # noqa: E402
    ref = {"bot_d": bot_d, "costs": costs, "engine": engine, "prereg": prereg, "stops": stops}

    import grokbot_famd as fam  # noqa: E402
    import grokbot_famd_core as core  # noqa: E402
    from freqtrade.data.history import load_pair_history  # noqa: E402
    from freqtrade.enums import CandleType  # noqa: E402

    t0 = time.time()
    grid = prereg_d.GRID
    if grid != core.GRID:
        raise SystemExit("the port's grid is not the registered grid")
    data = dataset.load_dataset(data_dir=os.path.expanduser(args.locked_data), verify=True,
                                lock_path=os.path.join(ref_dir, "dataset_lock.json"))
    holdout = prereg.HOLDOUT_START_MS
    with open(args.config) as fh:
        config = json.load(fh)
    strategies = {key: getattr(fam, name)(dict(config)) for key, name in fam.FAMD_CLASSES.items()}
    frames = {}
    for s in data.symbols:
        frames[s] = load_pair_history(pair=pair_of(s), timeframe="4h", datadir=Path(args.ft_data),
                                      data_format="feather", candle_type=CandleType.FUTURES)
    out = {
        "what": "GrokBot swing family D: Freqtrade port vs GrokBot implementation",
        "grokbot_ref": "research/swing-family-d-smc @ 17e6087 (GrokBot PR #33, NO-GO)",
        "dataset_sha256": data.sha256,
        "window": {"start": prereg.iso(prereg.TRADE_START_MS), "end": prereg.iso(holdout),
                   "indicators_from": prereg.iso(prereg.WARMUP_START_MS), "holdout": "not opened"},
        "costs": {"taker_fee": costs.BASELINE.taker_fee, "taker_slip": costs.BASELINE.taker_slip,
                  "freqtrade_fee": config["fee"]},
        "grid": [dict(m, label=member_label(m)) for m in grid],
    }

    # 1. signals
    rows, stop_rows = signal_parity(ref, data, frames, strategies, grid, holdout)
    bars = sum(r["bars"] for r in rows)
    bad = sum(r["mismatch_bars"] for r in rows)
    out["signals"] = {
        "per_symbol_member": rows, "bars": bars, "mismatch_bars": bad,
        "match_pct": pct(bars - bad, bars),
        "ref_long": sum(r["ref_long"] for r in rows), "ref_short": sum(r["ref_short"] for r in rows),
        "stops": {"per_symbol": stop_rows, "values": sum(r["values"] for r in stop_rows),
                  "mismatch": sum(r["mismatch"] for r in stop_rows)},
    }
    print("signals: %d bars, %d mismatches (%.4f%%); stops: %d values, %d mismatches  [%.0fs]" % (
        bars, bad, out["signals"]["match_pct"], out["signals"]["stops"]["values"],
        out["signals"]["stops"]["mismatch"], time.time() - t0))

    # 2. look-ahead
    out["lookahead"] = lookahead_check(core, frames, strategies, grid, args.cuts, args.seed)
    print("look-ahead: core %d values / %d mismatches; strategy %d / %d  [%.0fs]" % (
        out["lookahead"]["core"]["values_checked"], out["lookahead"]["core"]["mismatch"],
        out["lookahead"]["strategy"]["values_checked"], out["lookahead"]["strategy"]["mismatch"],
        time.time() - t0))

    # 4. warm-up sensitivity
    out["warmup_600"] = warmup_sensitivity(core, frames, grid)

    # 3. trades
    if not args.skip_trades:
        keys = [(k, st) for k in range(len(grid)) for st in SETUPS]
        results = run_freqtrade(args, [fam.FAMD_CLASSES[key] for key in keys], Path(args.bt_dir))
        print("freqtrade backtests done  [%.0fs]" % (time.time() - t0))
        last_bar = holdout - STEP_MS
        slip = costs.BASELINE.taker_slip
        table = []
        for k, st in keys:
            name = fam.FAMD_CLASSES[(k, st)]
            ft = [t for t in ft_trades(results[name]) if t["entry_bar"] >= prereg.TRADE_START_MS]
            per_symbol = {"trades": [], "rejections": {}, "refused_entries": [], "kill_switch_days": 0,
                          "signals_blocked": 0}
            for s in data.symbols:
                r = gb_run(ref, data, grid[k], st, symbols=[s])
                per_symbol["trades"] += r["trades"]
                per_symbol["refused_entries"] += r["refused_entries"]
                per_symbol["kill_switch_days"] += r["kill_switch_days"]
                per_symbol["signals_blocked"] += r["signals_blocked"]
                for why, n in r["rejections"].items():
                    per_symbol["rejections"][why] = per_symbol["rejections"].get(why, 0) + n
            port = gb_run(ref, data, grid[k], st)
            a = compare(ft, per_symbol["trades"], last_bar, slip)
            refused = {(r["symbol"], r["entry_bar"]) for r in per_symbol["refused_entries"]}
            for m in a["mismatches"]:
                if m["kind"] == "only_freqtrade" and (m["symbol"], m["entry_bar"]) in refused:
                    m["explanation"] = (
                        "GrokBot's engine refused this entry even with one symbol on the account "
                        "(%s): the port does not reproduce the engine's daily kill-switch / risk "
                        "budget." % ", ".join(sorted(per_symbol["rejections"])))
            b = compare(ft, port["trades"], last_bar, slip)
            row = {
                "member": k, "label": member_label(grid[k]), "setup": st, "strategy": name,
                "freqtrade": {"trades": len(ft), "reasons": reason_mix(ft),
                              "rejected_signals": results[name].get("rejected_signals"),
                              "long": sum(1 for t in ft if t["side"] == "long"),
                              "short": sum(1 for t in ft if t["side"] == "short")},
                "per_symbol": dict(a, reasons=reason_mix(per_symbol["trades"]),
                                   rejections=per_symbol["rejections"],
                                   refused_entries=per_symbol["refused_entries"],
                                   kill_switch_days=per_symbol["kill_switch_days"],
                                   signals_blocked=per_symbol["signals_blocked"]),
                "portfolio": dict(b, reasons=reason_mix(port["trades"]), rejections=port["rejections"],
                                  refused_entries=len(port["refused_entries"]),
                                  kill_switch_days=port["kill_switch_days"],
                                  signals_blocked=port["signals_blocked"], skipped=port["skipped"]),
            }
            # Reference B: every difference is the engine's portfolio risk budget at work.
            # "direct": the port's trade whose entry GrokBot's portfolio engine refused;
            # "knock_on": what follows while GrokBot is flat and the port is not (or the reverse).
            port_refused = {(r["symbol"], r["entry_bar"]) for r in port["refused_entries"]}
            pm = row["portfolio"].pop("mismatches")
            direct = sum(1 for m in pm if m["kind"] == "only_freqtrade"
                         and (m["symbol"], m["entry_bar"]) in port_refused)
            row["portfolio"]["mismatch_count"] = len(pm)
            row["portfolio"]["mismatch_classes"] = {
                "refused_entry_direct": direct,
                "knock_on_only_freqtrade": sum(1 for m in pm if m["kind"] == "only_freqtrade") - direct,
                "knock_on_only_grokbot": sum(1 for m in pm if m["kind"] == "only_grokbot"),
                "knock_on_exit_differs": sum(1 for m in pm if m["kind"] == "differs")}
            # the same engine, portfolio vs per symbol: identical trade keys = no coupling at all
            keys_a = {(t["symbol"], t["entry_bar"], t["exit_bar"], t["reason"], t["side"])
                      for t in per_symbol["trades"]}
            keys_b = {(t["symbol"], t["entry_bar"], t["exit_bar"], t["reason"], t["side"])
                      for t in port["trades"]}
            row["portfolio"]["grokbot_portfolio_vs_per_symbol"] = {
                "common": len(keys_a & keys_b), "only_per_symbol": len(keys_a - keys_b),
                "only_portfolio": len(keys_b - keys_a)}
            table.append(row)
            print("%-14s %s  FT %4d | per-symbol GB %4d match %7.3f%% (%d mismatches) | "
                  "portfolio GB %4d match %7.3f%% refusals %s" % (
                      row["label"], st, len(ft), a["grokbot_trades"], a["match_pct"],
                      len(a["mismatches"]), b["grokbot_trades"], b["match_pct"], port["rejections"]))
        tot_u = sum(r["per_symbol"]["union"] for r in table)
        tot_m = sum(r["per_symbol"]["matched"] for r in table)
        mism = [m for r in table for m in r["per_symbol"]["mismatches"]]
        out["trades"] = {"per_member_setup": table, "union": tot_u, "matched": tot_m,
                         "match_pct": pct(tot_m, tot_u), "mismatches": len(mism),
                         "unexplained": sum(1 for m in mism if not m.get("explanation"))}
        print("trades (reference A, per symbol): %d of %d matched = %.3f%%  [%.0fs]" % (
            tot_m, tot_u, pct(tot_m, tot_u), time.time() - t0))
        out["registered_walk_forward"] = registered_folds(args, fam, prereg, slip, ref, data, grid)
        for r in out["registered_walk_forward"]:
            print("published %s: %d trades, %d reproduced by Freqtrade (%.1f%%), rejections %s  [%.0fs]" % (
                r["artifact"], r["published_trades"], r["matched"], r["published_matched_pct"],
                r["published_rejections"], time.time() - t0))

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w") as fh:
        json.dump(out, fh, indent=1, sort_keys=True)
        fh.write("\n")
    print("wrote", args.out)


if __name__ == "__main__":
    main()
