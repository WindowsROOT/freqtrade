# HANDOFF - GB-25: port GrokBot swing family D into the Freqtrade fork

Branch `grokbot/family-d-smc` (worktree `~/GrokBot-freqtrade-famd`, base `upstream-develop-mirror` a9daebaaa).
DO NOT MERGE. Backtest only. Family D is NO-GO in GrokBot PR #33; this port does not change that.

## Goal
Port Family D (Pine "SMC+PA+BB [WindowsROOT]") as a Freqtrade strategy and prove bar-by-bar signal
parity and trade-list parity against the GrokBot implementation on the locked dataset.

## Done
- `user_data/strategies/grokbot_famd_core.py`: signals (7 registered grid members) + stop rules, pure Python.
- `user_data/strategies/grokbot_famd.py`: `GrokBotFamD` + 14 frozen classes (7 members x setups F / D), futures long/short.
- `scripts/grokbot/famd_prepare_data.py`: locked dataset -> Freqtrade feather files (hash-verified, cut at the holdout).
- `scripts/grokbot/famd_parity.py`: signal parity, look-ahead (prefix) check, trade parity, warm-up sensitivity.
- `tests/grokbot/test_grokbot_famd.py`; `user_data/config.grokbot.famd-parity.json`.
- Result file `docs/grokbot/parity-results/famd-parity.json`:
  signals 468,188 bars / 0 mismatches; stops 133,768 values / 0 mismatches; look-ahead 0 mismatches;
  trades 13,851 of 13,852 matched (1 explained: GrokBot entry on the last candle of the window).

- Reference B (GrokBot ten-coin portfolio) and reference C (published walk-forward artifacts, fold by fold) are in the
  same JSON: setup D 523 of 525 published trades reproduced, setup F 330 of 350; every difference is attributed to the
  engine's `daily_risk_budget` refusals (not ported) or to last-candle entries.
- `freqtrade lookahead-analysis` on six classes: no bias (`docs/grokbot/parity-results/famd-lookahead-analysis.csv`).
- Docs note `docs/grokbot/family-d-port.md` (Thai summary, 12 decisions, mapping, parity tables, every mismatch).
- `scripts/grokbot/famd_parity_tables.py` prints the markdown tables of the docs note from the JSON.
- Draft PR https://github.com/WindowsROOT/freqtrade/pull/3 (base `upstream-develop-mirror`, "DO NOT MERGE").

## Left
- Nothing required by GB-25. Open points are listed in section 8 of the docs note
  (stress-cost scenario not run in Freqtrade; portfolio risk rules not ported; ruff style findings in the new files).

## Next exact step
None pending. To re-verify: run steps 0 to 3 below, then
`$PY -I -B scripts/grokbot/famd_parity_tables.py docs/grokbot/parity-results/famd-parity.json` and compare with section 4
of the docs note. If the strategy or core file changes, the parity run must be repeated and the JSON committed
(a test reads it).

## Commands (from the worktree root; never from ~/GrokBot-freqtrade, the soak runs there)
```bash
cd ~/GrokBot-freqtrade-famd
PY=~/GrokBot-freqtrade/.venv-upstream/bin/python     # reused read-only, nothing is installed into it
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD

# 0. GrokBot reference snapshot (read-only export of commit 17e6087; gitignored)
mkdir -p user_data/grokbot_ref
git -C ~/GrokBot-swingD archive 17e6087 trading/swing/{smc,bot_d,prereg_d,prereg,stops,engine,costs,dataset,harness,metrics,benchmark}.py \
    trading/swing/dataset_lock.json | tar -x -C user_data/grokbot_ref

# 1. data (gitignored): locked dataset -> feather, cut at 2026-02-01
$PY -B scripts/grokbot/famd_prepare_data.py --source ~/GrokBot-swingD/trading/swing/data \
    --lock ~/GrokBot-swingD/trading/swing/dataset_lock.json --out user_data/data/grokbot_famd

# 2. parity (several minutes; Freqtrade backtest processes run one at a time)
$PY -B scripts/grokbot/famd_parity.py --ref user_data/grokbot_ref/trading/swing \
    --locked-data ~/GrokBot-swingD/trading/swing/data --out docs/grokbot/parity-results/famd-parity.json

# 3. tests
$PY -B -m pytest tests/grokbot -q -p no:cacheprovider
```

## Rules that must keep holding
- Never touch `~/GrokBot-freqtrade` (48h soak, PID 85218) or write into `~/GrokBot-swingD` / `~/GrokBot-followup`.
- No keys, no orders, no dry-run, no `freqtrade trade`. Never edit `.github/workflows/**`.
- PRs only inside WindowsROOT/freqtrade, base `upstream-develop-mirror`, draft, title with "DO NOT MERGE".
- The holdout (2026-02-01 onwards) stays closed: the converted data stops before it.
