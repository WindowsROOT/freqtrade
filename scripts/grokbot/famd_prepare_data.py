"""Convert GrokBot's locked swing dataset into Freqtrade data files for the family D parity
backtests.  Read-only on the source: nothing is written next to the locked files.

    PYTHONPATH=$PWD python scripts/grokbot/famd_prepare_data.py \
        --source ~/GrokBot-swingD/trading/swing/data \
        --lock   ~/GrokBot-swingD/trading/swing/dataset_lock.json \
        --out    user_data/data/grokbot_famd

* Every source file is hashed and compared with ``dataset_lock.json`` first; any difference
  aborts (the parity run must use exactly the bytes the study used).
* Only candles that open BEFORE the holdout start (2026-02-01 00:00 UTC) are written.  The
  family D pre-registration keeps the holdout closed; this port does not open it either.
* Written through Freqtrade's own data handler, FEATHER format, futures:
    futures/<COIN>_USDT_USDT-4h-futures.feather        the 4h klines, unchanged values
    futures/<COIN>_USDT_USDT-1h-funding_rate.feather   the real funding prints, snapped to the hour
    futures/<COIN>_USDT_USDT-1h-mark.feather           one row per funding print; the "mark" is
        the open of the 4h candle the print falls in - the price GrokBot's engine charges
        funding on (the dataset carries no mark-price history).
* Why feather and not json: Freqtrade reads json candles with pandas' fast float parser, which
  is off by one ulp on about a quarter of the low-priced coins' prices (0.2453 is read as
  0.24530000000000002).  That is enough to flip a wick comparison of the confluence filter and
  it moved 3 signal bars and 5 trades in the first parity run.  Feather stores the float64
  values exactly as ``float("0.2453")`` gives them, which is what GrokBot computes on.
"""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path

import pandas as pd

from freqtrade.data.history import get_datahandler
from freqtrade.data.history.datahandlers.idatahandler import get_candle_columns
from freqtrade.enums import CandleType

HOLDOUT_START_MS = 1769904000000          # 2026-02-01T00:00:00Z (GrokBot prereg.HOLDOUT_START_MS)
H1, H4 = 3600000, 14400000
UNIVERSE = ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT",
            "DOGEUSDT", "ADAUSDT", "AVAXUSDT", "LINKUSDT", "SUIUSDT")


def pair_of(symbol):
    return "%s/USDT:USDT" % symbol[:-4]


def file_stem(symbol):
    return "%s_USDT_USDT" % symbol[:-4]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify(source, lock_path):
    """Dataset hash, after checking every locked file byte for byte."""
    with open(lock_path) as fh:
        lock = json.load(fh)
    hashes = {name: sha256_file(os.path.join(source, name)) for name in lock["files"]}
    bad = sorted(k for k in hashes if hashes[k] != lock["files"][k])
    h = hashlib.sha256()
    for name in sorted(hashes):
        h.update(("%s:%s\n" % (name, hashes[name])).encode("utf-8"))
    if bad or h.hexdigest() != lock["dataset_sha256"]:
        raise SystemExit("dataset differs from dataset_lock.json: %s" % (", ".join(bad) or "hash"))
    return lock["dataset_sha256"]


def read_rows(path):
    with open(path, newline="") as fh:
        rows = list(csv.reader(fh))
    return rows[1:]


def dump(path, rows):
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(rows, fh, indent=1)
    os.replace(tmp, path)


def to_frame(rows, columns):
    df = pd.DataFrame(rows, columns=columns)
    df["date"] = pd.to_datetime(df["date"], unit="ms", utc=True)
    return df.astype({c: "float64" for c in columns[1:]})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True, help="GrokBot trading/swing/data (read only)")
    ap.add_argument("--lock", required=True, help="GrokBot trading/swing/dataset_lock.json")
    ap.add_argument("--out", required=True, help="Freqtrade datadir to write (gitignored)")
    args = ap.parse_args()
    source, out = os.path.expanduser(args.source), os.path.expanduser(args.out)
    if os.path.commonpath([os.path.realpath(source), os.path.realpath(out)]) == os.path.realpath(source):
        raise SystemExit("refusing to write inside the locked dataset")
    sha = verify(source, os.path.expanduser(args.lock))
    os.makedirs(os.path.join(out, "futures"), exist_ok=True)
    handler = get_datahandler(Path(out), "feather")
    ohlcv = get_candle_columns(CandleType.FUTURES)
    fund_cols = get_candle_columns(CandleType.FUNDING_RATE)
    summary = {"dataset_sha256": sha, "holdout_start_ms": HOLDOUT_START_MS, "format": "feather",
               "pairs": {}}
    for s in UNIVERSE:
        klines = [[int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])]
                  for r in read_rows(os.path.join(source, "klines", "%s_4h.csv" % s))
                  if int(r[0]) < HOLDOUT_START_MS]
        opens = {k[0]: k[1] for k in klines}
        funding, mark, seen = [], [], set()
        for r in read_rows(os.path.join(source, "funding", "%s.csv" % s)):
            ts = int(round(int(r[0]) / float(H1))) * H1
            px = opens.get(ts - ts % H4)
            if ts >= HOLDOUT_START_MS or px is None or ts in seen:
                continue
            seen.add(ts)
            funding.append([ts, float(r[1])])
            mark.append([ts, px, px, px, px, 0.0])
        funding.sort()
        mark.sort()
        pair = pair_of(s)
        handler.ohlcv_store(pair, "4h", to_frame(klines, ohlcv), CandleType.FUTURES)
        handler.ohlcv_store(pair, "1h", to_frame(funding, fund_cols), CandleType.FUNDING_RATE)
        handler.ohlcv_store(pair, "1h", to_frame(mark, ohlcv), CandleType.MARK)
        back = handler.ohlcv_load(pair, "4h", candle_type=CandleType.FUTURES, fill_missing=False,
                                  drop_incomplete=False, startup_candles=0)
        exact = all(back[c].tolist() == [k[i] for k in klines] for i, c in enumerate(ohlcv) if i)
        if not exact or len(back) != len(klines):
            raise SystemExit("%s: stored candles do not read back bit-identical" % s)
        summary["pairs"][pair] = {"candles": len(klines), "first_ms": klines[0][0],
                                  "last_ms": klines[-1][0], "funding_prints": len(funding),
                                  "reads_back_bit_identical": True}
    dump(os.path.join(out, "famd_source.json"), summary)
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
