"""Indicators and signals of GrokBot's "simple BB + ATR DCA" study (GrokBot PR #23).

Line-for-line port of ``trading/scalping/research/simple_bb_atr_dca/sbd_core.py`` (indicator
part) so the Freqtrade strategies see exactly the same signals.  Plain Python on lists, all
causal: everything at index i uses bars <= i.
"""
from pandas import DataFrame

BB_N, BB_K, ATR_N = 20, 2.0, 14
DONCHIAN_N, PIVOT_L, PIVOT_KEEP, SR_Z, STOP_ATR = 50, 5, 200, 1.0, 3.0
DETECTORS = ("bb", "donchian", "pivot")


def bollinger(c, n=BB_N, k=BB_K):
    """(mid, upper, lower): SMA(n) +/- k x population stdev of the last n closes."""
    mid, up, lo = [None] * len(c), [None] * len(c), [None] * len(c)
    for i in range(n - 1, len(c)):
        w = c[i - n + 1:i + 1]
        m = sum(w) / n
        sd = (sum((x - m) ** 2 for x in w) / n) ** 0.5
        mid[i], up[i], lo[i] = m, m + k * sd, m - k * sd
    return mid, up, lo


def atr_wilder(h, l, c, n=ATR_N):
    """Wilder ATR: first value = mean of the first n true ranges (bars 1..n), then smoothed."""
    out = [None] * len(c)
    if len(c) <= n:
        return out
    tr = [h[i] - l[i] if i == 0 else max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
          for i in range(len(c))]
    a = sum(tr[1:n + 1]) / n
    out[n] = a
    for i in range(n + 1, len(c)):
        a = (a * (n - 1) + tr[i]) / n
        out[i] = a
    return out


def donchian_prev(h, l, n=DONCHIAN_N):
    """(support, resistance) = lowest low / highest high of the PREVIOUS n bars (bar i excluded)."""
    sup, res = [None] * len(h), [None] * len(h)
    for i in range(n, len(h)):
        sup[i], res[i] = min(l[i - n:i]), max(h[i - n:i])
    return sup, res


def pivots(h, l, L=PIVOT_L):
    """Fractal pivots as (confirm_index, pivot_index, price); usable only from confirm_index = j + L."""
    lows, highs = [], []
    for j in range(L, len(h) - L):
        if l[j] < min(l[j - L:j]) and l[j] <= min(l[j + 1:j + L + 1]):
            lows.append((j + L, j, l[j]))
        if h[j] > max(h[j - L:j]) and h[j] >= max(h[j + 1:j + L + 1]):
            highs.append((j + L, j, h[j]))
    return lows, highs


def cluster(prices, tol):
    """Merge sorted prices into levels: a price joins the current level while within tol of its mean."""
    levels, cur = [], []
    for p in sorted(prices):
        if cur and p - sum(cur) / len(cur) > tol:
            levels.append(sum(cur) / len(cur))
            cur = []
        cur.append(p)
    if cur:
        levels.append(sum(cur) / len(cur))
    return levels


def _near_levels(piv, c, atr, keep=PIVOT_KEEP, z=SR_Z):
    """near[i] = a clustered level built from pivots confirmed by bar i (not older than keep bars)
    lies within z x ATR of close[i]."""
    near, active, p = [False] * len(c), [], 0
    for i in range(len(c)):
        while p < len(piv) and piv[p][0] <= i:
            active.append(piv[p])
            p += 1
        if active and active[0][1] < i - keep:
            active = [x for x in active if x[1] >= i - keep]
        if atr[i] is None or not active:
            continue
        tol = z * atr[i]
        near[i] = any(abs(c[i] - lv) <= tol for lv in cluster([x[2] for x in active], atr[i]))
    return near


def signals(o, h, l, c, detector):
    """(atr, entry, exit) lists for one detector: 'bb', 'donchian' or 'pivot'."""
    if detector not in DETECTORS:
        raise ValueError("unknown detector %r" % (detector,))
    n = len(c)
    _, up, lo = bollinger(c)
    atr = atr_wilder(h, l, c)
    ok = [lo[i] is not None and atr[i] is not None for i in range(n)]
    below = [ok[i] and c[i] < lo[i] for i in range(n)]
    above = [ok[i] and c[i] > up[i] for i in range(n)]
    if detector == "bb":
        return atr, below, above
    if detector == "donchian":
        sup, res = donchian_prev(h, l)
        entry = [below[i] and sup[i] is not None and abs(c[i] - sup[i]) <= SR_Z * atr[i]
                 for i in range(n)]
        exit_ = [above[i] or (ok[i] and res[i] is not None and c[i] >= res[i] - SR_Z * atr[i])
                 for i in range(n)]
        return atr, entry, exit_
    plow, phigh = pivots(h, l)
    near_s, near_r = _near_levels(plow, c, atr), _near_levels(phigh, c, atr)
    return (atr, [below[i] and near_s[i] for i in range(n)],
            [above[i] or (ok[i] and near_r[i]) for i in range(n)])


def add_signals(dataframe: DataFrame, detector: str) -> DataFrame:
    """Add sbd_atr / sbd_entry / sbd_exit columns (values of bar i use bars <= i only)."""
    o, h, l, c = (dataframe[k].astype(float).tolist() for k in ("open", "high", "low", "close"))
    atr, entry, exit_ = signals(o, h, l, c, detector)
    dataframe["sbd_atr"] = [float("nan") if a is None else a for a in atr]
    dataframe["sbd_entry"] = [1 if x else 0 for x in entry]
    dataframe["sbd_exit"] = [1 if x else 0 for x in exit_]
    return dataframe
