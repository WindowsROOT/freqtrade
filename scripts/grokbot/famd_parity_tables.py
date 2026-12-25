"""Markdown tables of docs/grokbot/parity-results/famd-parity.json (for family-d-port.md).

    python -I scripts/grokbot/famd_parity_tables.py docs/grokbot/parity-results/famd-parity.json

Standard library only.
"""
import json
import sys


def main():
    with open(sys.argv[1]) as fh:
        r = json.load(fh)
    grid = r["grid"]
    sig = r["signals"]
    symbols = sorted({x["symbol"] for x in sig["per_symbol_member"]})
    cell = {(x["symbol"], x["member"]): x for x in sig["per_symbol_member"]}

    print("### Signal parity per symbol and member (long / short signal bars; mismatching bars)\n")
    print("| Symbol | Bars | " + " | ".join(m["label"] for m in grid) + " | Mismatch |")
    print("|---|---|" + "---|" * len(grid) + "---|")
    for s in symbols:
        row = [cell[(s, k)] for k in range(len(grid))]
        print("| %s | %s | %s | %d |" % (
            s, format(row[0]["bars"], ","),
            " | ".join("%d / %d" % (x["ref_long"], x["ref_short"]) for x in row),
            sum(x["mismatch_bars"] for x in row)))
    tot = [[cell[(s, k)] for s in symbols] for k in range(len(grid))]
    print("| **All** | %s | %s | **%d** |" % (
        format(sum(x["bars"] for x in tot[0]), ","),
        " | ".join("%d / %d" % (sum(x["ref_long"] for x in col), sum(x["ref_short"] for x in col))
                   for col in tot), sig["mismatch_bars"]))
    print("\n| Member | Bars compared | GrokBot long / short | Port long / short | Mismatch | Match |")
    print("|---|---|---|---|---|---|")
    for k, m in enumerate(grid):
        col = tot[k]
        bars, bad = sum(x["bars"] for x in col), sum(x["mismatch_bars"] for x in col)
        print("| %d `%s` | %s | %d / %d | %d / %d | %d | %.2f%% |" % (
            k, m["label"], format(bars, ","), sum(x["ref_long"] for x in col),
            sum(x["ref_short"] for x in col), sum(x["ft_long"] for x in col),
            sum(x["ft_short"] for x in col), bad, 100.0 * (bars - bad) / bars))
    print("| **All** | %s | %d / %d | | **%d** | **%.2f%%** |" % (
        format(sig["bars"], ","), sig["ref_long"], sig["ref_short"], sig["mismatch_bars"],
        sig["match_pct"]))

    t = r["trades"]
    print("\n### Trade parity, reference A: GrokBot engine per symbol\n")
    print("| Member | Setup | Strategy class | Freqtrade trades (long / short) | GrokBot trades | "
          "Matched | Match | Mismatches |")
    print("|---|---|---|---|---|---|---|---|")
    for x in t["per_member_setup"]:
        a = x["per_symbol"]
        print("| %d `%s` | %s | `%s` | %d (%d / %d) | %d | %d | %.3f%% | %d |" % (
            x["member"], x["label"], x["setup"], x["strategy"], x["freqtrade"]["trades"],
            x["freqtrade"]["long"], x["freqtrade"]["short"], a["grokbot_trades"], a["matched"],
            a["match_pct"], len(a["mismatches"])))
    print("| **All** | | | | | **%d of %d** | **%.3f%%** | **%d** (unexplained: %d) |" % (
        t["matched"], t["union"], t["match_pct"], t["mismatches"], t["unexplained"]))

    print("\n### Exit reasons of the matched trades (Freqtrade = GrokBot per symbol)\n")
    reasons = sorted({k for x in t["per_member_setup"] for k in x["per_symbol"]["reasons"]})
    print("| Member | Setup | " + " | ".join(reasons) + " |")
    print("|---|---|" + "---|" * len(reasons))
    for x in t["per_member_setup"]:
        print("| `%s` | %s | %s |" % (x["label"], x["setup"], " | ".join(
            "%d / %d" % (x["freqtrade"]["reasons"].get(k, 0), x["per_symbol"]["reasons"].get(k, 0))
            for k in reasons)))

    print("\n### Fill prices of the matched trades (after removing GrokBot's 2 bps slippage)\n")
    agg = {}
    for x in t["per_member_setup"]:
        for k, v in x["per_symbol"]["prices"]["by_reason"].items():
            a = agg.setdefault(k, {"trades": 0, "entry": 0.0, "exit": 0.0})
            a["trades"] += v["trades"]
            a["entry"] = max(a["entry"], v["entry_max_rel"])
            a["exit"] = max(a["exit"], v["exit_max_rel"])
    print("| Exit reason | Trades | Largest entry price difference | Largest exit price difference |")
    print("|---|---|---|---|")
    for k, v in sorted(agg.items()):
        print("| %s | %d | %.4f bps | %.4f bps |" % (k, v["trades"], v["entry"] * 1e4, v["exit"] * 1e4))

    print("\n### Trade parity, reference B: GrokBot's registered ten-coin portfolio run\n")
    print("| Member | Setup | Freqtrade trades | GrokBot portfolio trades | Matched | Match | "
          "GrokBot refusals (daily risk budget) | Port trades GrokBot refused | Knock-on differences |")
    print("|---|---|---|---|---|---|---|---|---|")
    for x in t["per_member_setup"]:
        b = x["portfolio"]
        c = b["mismatch_classes"]
        print("| `%s` | %s | %d | %d | %d | %.1f%% | %d | %d | %d |" % (
            x["label"], x["setup"], x["freqtrade"]["trades"], b["grokbot_trades"], b["matched"],
            b["match_pct"], sum(b["rejections"].values()), c["refused_entry_direct"],
            b["mismatch_count"] - c["refused_entry_direct"]))

    print("\n### Trade parity, reference C: the published walk-forward artifacts, fold by fold\n")
    print("| Setup | Fold (OOS window) | Member selected by the study | Published trades | "
          "Freqtrade trades | Reproduced | Only Freqtrade (of which refused by the engine) | "
          "Only GrokBot (of which last-candle entries) |")
    print("|---|---|---|---|---|---|---|---|")
    for x in r["registered_walk_forward"]:
        for f in x["folds"]:
            print("| %s | %d (%s to %s) | `%s` | %d | %d | %d | %d (%d) | %d (%d) |" % (
                x["setup"], f["fold"], f["oos_start"][:10], f["oos_end"][:10], grid[f["member"]]["label"],
                f["grokbot_trades"], f["freqtrade_trades"], f["matched"], f["only_freqtrade"],
                f["only_freqtrade_refused_by_engine"], f["only_grokbot"], f["last_candle_entries"]))
        print("| **%s** | all six | | **%d** | **%d** | **%d (%.1f%% of published)** | %d (%d) | %d (%d) |" % (
            x["setup"], x["published_trades"], x["freqtrade_trades"], x["matched"],
            x["published_matched_pct"], sum(f["only_freqtrade"] for f in x["folds"]),
            sum(f["only_freqtrade_refused_by_engine"] for f in x["folds"]),
            sum(f["only_grokbot"] for f in x["folds"]),
            sum(f["last_candle_entries"] for f in x["folds"])))
        print("| | engine re-run reproduces the published trades | %s | | | | | |" % (
            "yes, all six folds" if all(f["engine_rerun_reproduces_published"] for f in x["folds"])
            else "NO"))
        print("| | published refusals | %s | | | | | |" % json.dumps(x["published_rejections"]))

    print("\n### Warm-up sensitivity: indicators started 600 candles earlier instead of at 2023-01-01\n")
    print("| Member | Bars compared | Signal bars (full history) | Bars whose signal changes |")
    print("|---|---|---|---|")
    for x in r["warmup_600"]:
        print("| `%s` | %s | %d | %d |" % (x["label"], format(x["bars"], ","), x["signal_bars"],
                                         x["changed_bars"]))

    la = r["lookahead"]
    print("\nlook-ahead: core %s values, %d mismatches; strategy path %s values, %d mismatches" % (
        format(la["core"]["values_checked"], ","), la["core"]["mismatch"],
        format(la["strategy"]["values_checked"], ","), la["strategy"]["mismatch"]))
    for x in t["per_member_setup"]:
        for m in x["per_symbol"]["mismatches"]:
            print("mismatch:", x["strategy"], json.dumps(m))


if __name__ == "__main__":
    main()
