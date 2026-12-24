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

## Left
- docs note `docs/grokbot/family-d-port.md` (Thai summary + parity tables), freqtrade lookahead-analysis attempt,
  final test run, draft PR.

## Next exact step
See "Commands" below; re-run the parity script, then write the docs note from the JSON.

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

# 2. parity (about 100 s; runs one Freqtrade backtest process with the 14 classes)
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
