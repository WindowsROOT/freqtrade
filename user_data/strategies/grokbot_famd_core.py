"""Swing family D core: the signals of the Pine indicator "SMC+PA+BB [WindowsROOT]" on CLOSED
bars and the pre-registered stop rules.  Pure Python, standard library only.

Ported from GrokBot ``trading/swing/smc.py``, ``stops.py`` and ``prereg_d.py`` (branch
``research/swing-family-d-smc``, commit 17e6087, GrokBot PR #33, verdict NO-GO).  The
arithmetic is kept in the SAME order as the source on purpose: the port is checked bar by bar
against the GrokBot implementation and a reordered sum can flip a crossover by one ulp.

Rules of the road (unchanged from the source):

* element ``i`` of every output depends on elements ``<= i`` only (no look-ahead);
* a swing level exists from its CONFIRMATION bar (``length`` bars after the pivot);
* signals are ``+1`` (bullish alert), ``-1`` (bearish alert) or ``0``; when a rule's bullish
  and bearish alerts are both true on one bar the signal is ``0``;
* Pine semantics: ``ta.crossover(a, b)`` = ``a > b and a[1] <= b[1]``; ``ta.ema`` / ``ta.rma``
  are seeded with the simple mean of their first ``length`` values; ``ta.stdev`` is the
  population standard deviation.

Nothing here can place an order.  This file imports nothing from Freqtrade.
"""
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

Series = List[Optional[float]]

LONG, SHORT = "long", "short"

# --------------------------------------------------------------------------- registered grid
RULE_SWING, RULE_INTERNAL, RULE_EMA, RULE_BBRSI, RULE_FVG = "swing", "internal", "ema", "bbrsi", "fvg"
# Pre-registration section 2.5: the seven grid members, default (Pine inputs) first.
GRID: List[Dict[str, Any]] = [
    {"rule": RULE_SWING, "length": 50},
    {"rule": RULE_SWING, "length": 20},
    {"rule": RULE_INTERNAL, "confluence": False},
    {"rule": RULE_INTERNAL, "confluence": True},
    {"rule": RULE_EMA},
    {"rule": RULE_BBRSI},
    {"rule": RULE_FVG},
]
SETUP_FIXED, SETUP_DYNAMIC = "F", "D"
SETUPS = (SETUP_FIXED, SETUP_DYNAMIC)

# --------------------------------------------------------------------------- fixed values
INTERNAL_LENGTH = 5
INTERNAL_REFERENCE_SWING_LENGTH = 50
EMA_FAST, EMA_SLOW = 21, 55
RSI_LENGTH, RSI_LEVEL = 6, 50.0
BB_LENGTH, BB_MULT = 200, 2.0
FVG_AUTO_THRESHOLD = True

RISK_FRAC = 0.0025                 # 0.25% of equity per trade
MAX_HOLD_BARS = 180                # time stop: 30 days of 4h bars
MAX_LEVERAGE = 3.0                 # isolated, per position
MAX_STOP_DISTANCE = 0.25           # engine: a fill further than 25% from its stop is refused
STOP_ATR_PERIOD = 14
STOP_SL_ATR_MULT = 2.0
STOP_TRAIL_ATR_MULT = 3.0
STOP_MIN_STOP_COST_MULT = 5.0
STOP_MAX_STOP_PCT = 0.25
STOP_BREAKEVEN_TRIGGER_R = 1.0

# GrokBot ``costs.BASELINE``: 5 bps taker fee + 2 bps slippage per taker side.
TAKER_FEE = 0.0005
TAKER_SLIP = 0.0002
ROUND_TRIP_COST = 2.0 * (TAKER_FEE + TAKER_SLIP)
ENGINE_EPS = 1e-9

# exit reasons (GrokBot names)
OPPOSITE_SIGNAL, TIME_STOP, STOP_GAP = "opposite_signal", "time_stop", "stop_gap"
TRAIL_CLOSE, BREAKEVEN_CLOSE = "trail_stop", "breakeven_stop"
TOO_TIGHT, TOO_WIDE, NO_ATR = "stop_too_tight", "stop_too_wide", "no_atr"


def validate_member(member: Mapping[str, Any]) -> Dict[str, Any]:
    """Only the registered grid members are accepted."""
    m = dict(member)
    if m not in GRID:
        raise ValueError("not a registered family D grid member: %r" % (m,))
    return m


def member_from(rule: str, length: Optional[int] = None, confluence: Optional[bool] = None) -> Dict[str, Any]:
    """Grid member from flat attributes (the unused ones are ignored)."""
    if rule == RULE_SWING:
        return validate_member({"rule": rule, "length": length})
    if rule == RULE_INTERNAL:
        return validate_member({"rule": rule, "confluence": bool(confluence)})
    return validate_member({"rule": rule})


# --------------------------------------------------------------------------- moving averages
def sma(values: Sequence[float], length: int) -> Series:
    """Simple mean of the last ``length`` values; None until that many exist."""
    out: Series = [None] * len(values)
    total = 0.0
    for i, v in enumerate(values):
        total += v
        if i >= length:
            total -= values[i - length]
        if i >= length - 1:
            out[i] = total / length
    return out


def ema(values: Sequence[float], length: int) -> Series:
    """``ta.ema``: alpha = 2 / (length + 1), seeded with the SMA of the first ``length`` values."""
    out: Series = [None] * len(values)
    if length < 1 or len(values) < length:
        return out
    alpha = 2.0 / (length + 1.0)
    prev = sum(values[:length]) / length
    out[length - 1] = prev
    for i in range(length, len(values)):
        prev = alpha * values[i] + (1.0 - alpha) * prev
        out[i] = prev
    return out


def rma(values: Sequence[Optional[float]], length: int) -> Series:
    """``ta.rma`` (Wilder): alpha = 1 / length, seeded with the SMA of the first ``length``
    defined values.  Leading None values are skipped."""
    out: Series = [None] * len(values)
    start = 0
    while start < len(values) and values[start] is None:
        start += 1
    if length < 1 or len(values) - start < length:
        return out
    prev = sum(values[start:start + length]) / length      # type: ignore[arg-type]
    out[start + length - 1] = prev
    alpha = 1.0 / length
    for i in range(start + length, len(values)):
        prev = alpha * values[i] + (1.0 - alpha) * prev    # type: ignore[operator]
        out[i] = prev
    return out


def rsi(closes: Sequence[float], length: int) -> Series:
    """``ta.rsi``: 100 - 100 / (1 + rma(up) / rma(down)).  100 when there is no down move,
    None when there is no move at all."""
    n = len(closes)
    up: Series = [None] * n
    down: Series = [None] * n
    for i in range(1, n):
        ch = closes[i] - closes[i - 1]
        up[i], down[i] = max(ch, 0.0), max(-ch, 0.0)
    ru, rd = rma(up, length), rma(down, length)
    out: Series = [None] * n
    for i in range(n):
        u, d = ru[i], rd[i]
        if u is None or d is None:
            continue
        if d == 0.0:
            out[i] = 100.0 if u > 0.0 else None
        else:
            out[i] = 100.0 - 100.0 / (1.0 + u / d)
    return out


def bollinger(closes: Sequence[float], length: int, mult: float) -> Tuple[Series, Series, Series]:
    """(basis, upper, lower): SMA +/- ``mult`` x population standard deviation of the last
    ``length`` closes, each window recomputed from its own values."""
    n = len(closes)
    basis: Series = [None] * n
    upper: Series = [None] * n
    lower: Series = [None] * n
    for i in range(length - 1, n):
        window = closes[i - length + 1:i + 1]
        m = sum(window) / length
        var = sum((x - m) * (x - m) for x in window) / length
        dev = mult * (var ** 0.5)
        basis[i], upper[i], lower[i] = m, m + dev, m - dev
    return basis, upper, lower


def _cross(a_prev: Optional[float], b_prev: Optional[float], a: Optional[float], b: Optional[float]) -> int:
    """+1 for ``ta.crossover(a, b)``, -1 for ``ta.crossunder(a, b)``, else 0."""
    if a_prev is None or b_prev is None or a is None or b is None:
        return 0
    if a > b and a_prev <= b_prev:
        return 1
    if a < b and a_prev >= b_prev:
        return -1
    return 0


# --------------------------------------------------------------------------- swings and structure
def swings(highs: Sequence[float], lows: Sequence[float], length: int) -> Tuple[Series, Series]:
    """The Pine ``swings(len)``.  ``tops[i]`` is the high of bar ``i - length`` when bar ``i``
    CONFIRMS it as a swing top (that high is above every high of the ``length`` bars after it
    and the leg state flips), else None; ``btms`` mirrors it.  The state starts at 0."""
    n = len(highs)
    tops: Series = [None] * n
    btms: Series = [None] * n
    state = 0
    for i in range(length, n):
        prev = state
        if highs[i - length] > max(highs[i - length + 1:i + 1]):
            state = 0
        elif lows[i - length] < min(lows[i - length + 1:i + 1]):
            state = 1
        if state == 0 and prev != 0:
            tops[i] = highs[i - length]
        if state == 1 and prev != 1:
            btms[i] = lows[i - length]
    return tops, btms


def structure(opens: Sequence[float], highs: Sequence[float], lows: Sequence[float],
              closes: Sequence[float], swing_length: int, internal_length: int,
              confluence: bool = False) -> Dict[str, List[int]]:
    """Swing and internal BOS / CHoCH, bar by bar, in the Pine's order of evaluation:
    pivots update first, then internal bullish, swing bullish, internal bearish, swing
    bearish.  Returns ``{"swing": [...], "internal": [...]}`` (+1, -1, 0 per bar).  When both
    sides fire on one bar the signal is 0 but the Pine state is still updated in order."""
    n = len(closes)
    tops, btms = swings(highs, lows, swing_length)
    itops, ibtms = swings(highs, lows, internal_length)
    out_s, out_i = [0] * n, [0] * n
    top_y = btm_y = itop_y = ibtm_y = 0.0
    top_cross = btm_cross = itop_cross = ibtm_cross = True
    bull_ok = bear_ok = True
    p_close: Optional[float] = None
    p_top = p_btm = p_itop = p_ibtm = 0.0
    for i in range(n):
        o, h, l, c = opens[i], highs[i], lows[i], closes[i]
        if tops[i] is not None:
            top_cross, top_y = True, tops[i]
        if itops[i] is not None:
            itop_cross, itop_y = True, itops[i]
        if btms[i] is not None:
            btm_cross, btm_y = True, btms[i]
        if ibtms[i] is not None:
            ibtm_cross, ibtm_y = True, ibtms[i]
        if confluence:
            wick, ref = h - max(c, o), min(c, o - l)       # as literally written in the Pine
            bull_ok, bear_ok = wick > ref, wick < ref
        ib = sb = ie = se = False                             # the four possible events
        if p_close is not None:
            if c > itop_y and p_close <= p_itop and itop_cross and top_y != itop_y and bull_ok:
                ib, itop_cross = True, False
            if c > top_y and p_close <= p_top and top_cross:
                sb, top_cross = True, False
            if c < ibtm_y and p_close >= p_ibtm and ibtm_cross and btm_y != ibtm_y and bear_ok:
                ie, ibtm_cross = True, False
            if c < btm_y and p_close >= p_btm and btm_cross:
                se, btm_cross = True, False
        if ib != ie:
            out_i[i] = 1 if ib else -1
        if sb != se:
            out_s[i] = 1 if sb else -1
        p_close, p_top, p_btm, p_itop, p_ibtm = c, top_y, btm_y, itop_y, ibtm_y
    return {"swing": out_s, "internal": out_i}


# --------------------------------------------------------------------------- the other rules
def ema_cross(closes: Sequence[float], fast: int, slow: int) -> List[int]:
    """+1 when EMA(fast) crosses above EMA(slow) on this bar, -1 when it crosses below."""
    f, s = ema(closes, fast), ema(closes, slow)
    return [0] + [_cross(f[i - 1], s[i - 1], f[i], s[i]) for i in range(1, len(closes))]


def bb_rsi(closes: Sequence[float], rsi_length: int, level: float, bb_length: int, mult: float) -> List[int]:
    """+1: ``crossover(rsi, level) and crossover(close, bb_lower)`` on one bar.
    -1: ``crossunder(rsi, level) and crossunder(close, bb_upper)``."""
    r = rsi(closes, rsi_length)
    _basis, upper, lower = bollinger(closes, bb_length, mult)
    out = [0] * len(closes)
    for i in range(1, len(closes)):
        rc = _cross(r[i - 1], level, r[i], level)
        long = rc == 1 and _cross(closes[i - 1], lower[i - 1], closes[i], lower[i]) == 1
        short = rc == -1 and _cross(closes[i - 1], upper[i - 1], closes[i], upper[i]) == -1
        if long != short:
            out[i] = 1 if long else -1
    return out


def fvg(opens: Sequence[float], highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
        auto_threshold: bool = True) -> List[int]:
    """Fair value gaps on the chart timeframe, known at the close of the third bar.
    ``delta = (close[1] - open[1]) / open[1] * 100``; threshold = 2 x (running sum of
    ``|delta|``) / bar_index when ``auto_threshold`` else 0."""
    n = len(closes)
    out = [0] * n
    total = 0.0
    for i in range(1, n):
        o1, c1 = opens[i - 1], closes[i - 1]
        delta = (c1 - o1) / o1 * 100.0 if o1 else 0.0
        total += abs(delta)
        if i < 2:
            continue
        threshold = 2.0 * total / i if auto_threshold else 0.0
        h2, l2 = highs[i - 2], lows[i - 2]
        bull = lows[i] > h2 and c1 > h2 and delta > threshold
        bear = highs[i] < l2 and c1 < l2 and -delta > threshold
        if bull != bear:
            out[i] = 1 if bull else -1
    return out


def member_signals(opens: Sequence[float], highs: Sequence[float], lows: Sequence[float],
                   closes: Sequence[float], member: Mapping[str, Any]) -> List[int]:
    """The +1 / -1 / 0 signal series of one registered grid member."""
    m = validate_member(member)
    rule = m["rule"]
    if rule == RULE_SWING:
        return structure(opens, highs, lows, closes, m["length"], INTERNAL_LENGTH)["swing"]
    if rule == RULE_INTERNAL:
        return structure(opens, highs, lows, closes, INTERNAL_REFERENCE_SWING_LENGTH, INTERNAL_LENGTH,
                         confluence=m["confluence"])["internal"]
    if rule == RULE_EMA:
        return ema_cross(closes, EMA_FAST, EMA_SLOW)
    if rule == RULE_BBRSI:
        return bb_rsi(closes, RSI_LENGTH, RSI_LEVEL, BB_LENGTH, BB_MULT)
    return fvg(opens, highs, lows, closes, FVG_AUTO_THRESHOLD)


# --------------------------------------------------------------------------- stops (stops.py)
def atr_series(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
               period: int = STOP_ATR_PERIOD) -> Series:
    """Simple mean of the true range of the last ``period`` bars (NOT Wilder), the harness
    definition; None until ``period + 1`` bars exist.  Each window is summed on its own, oldest
    first, exactly like ``stops.atr``."""
    n = len(closes)
    tr: List[float] = [0.0] * n
    for i in range(1, n):
        tr[i] = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
    out: Series = [None] * n
    for i in range(period, n):
        out[i] = sum(tr[i - period + 1:i + 1]) / period
    return out


def initial_stop(side: str, ref: float, atr_value: float, sl_atr_mult: float = STOP_SL_ATR_MULT) -> float:
    """Signal close -/+ ``sl_atr_mult`` x ATR."""
    dist = sl_atr_mult * atr_value
    return ref - dist if side == LONG else ref + dist


def entry_stop(side: str, ref: float, atr_value: Optional[float]) -> Tuple[Optional[float], Optional[str]]:
    """(stop, None) for a signal at a bar close ``ref``, or (None, reason) when the stop filter
    skips it: no ATR yet, closer than 5 x the baseline round-trip cost, or further than 25%."""
    if atr_value is None or not atr_value > 0:
        return None, NO_ATR
    stop = initial_stop(side, ref, atr_value)
    if not stop > 0:
        return None, TOO_WIDE
    dist = abs(ref - stop) / ref
    if dist < STOP_MIN_STOP_COST_MULT * ROUND_TRIP_COST:
        return None, TOO_TIGHT
    if dist > STOP_MAX_STOP_PCT:
        return None, TOO_WIDE
    return stop, None


def entry_fill(side: str, open_price: float) -> float:
    """GrokBot's taker entry fill: the bar open plus slippage against the trade."""
    return open_price * (1.0 + (1 if side == LONG else -1) * TAKER_SLIP)


def fill_refusal(side: str, open_price: float, stop: float) -> Optional[str]:
    """Why the engine drops a market entry at this bar's open, or None.  ``gap_through_stop``:
    the bar opens at or through the stop.  ``stop_distance``: the slipped fill is on the wrong
    side of the stop or further than 25% from it."""
    d = 1 if side == LONG else -1
    if (open_price <= stop) if d > 0 else (open_price >= stop):
        return "gap_through_stop"
    fill = entry_fill(side, open_price)
    if d * (fill - stop) <= 0 or abs(fill - stop) / fill > MAX_STOP_DISTANCE + ENGINE_EPS:
        return "stop_distance"
    return None


def unit_worst_loss(side: str, fill: float, stop: float) -> float:
    """Worst-case loss per unit if the stop is hit: distance to the slipped stop fill plus the
    entry fee and the taker exit fee (engine ``unit_worst_loss``)."""
    d = 1 if side == LONG else -1
    sf = stop * (1.0 - d * TAKER_SLIP)
    return d * (fill - sf) + fill * TAKER_FEE + sf * TAKER_FEE


def position_notional(equity: float, side: str, fill: float, stop: float,
                      risk_frac: float = RISK_FRAC, max_leverage: float = MAX_LEVERAGE) -> float:
    """Notional that risks ``risk_frac`` of equity at the stop, capped at ``max_leverage`` x
    equity (the engine's per-position cap).  0 when it cannot be sized."""
    unit = unit_worst_loss(side, fill, stop)
    if unit <= 0 or equity <= 0:
        return 0.0
    qty = min(risk_frac * equity / unit, max_leverage * equity / fill)
    return qty * fill


def stop_step(setup: str, side: str, fill: float, stop_initial: float, level: float,
              best: Optional[float], high: float, low: float, close: float,
              atr_value: Optional[float]) -> Tuple[float, float, Optional[str]]:
    """One bar CLOSE of ``stops.DynamicStops.manage`` for an open position.

    ``level`` is the stop in force during the bar that just closed, ``best`` the best price of
    the closed bars since entry before this one (None on the entry bar).  Returns
    ``(new_level, new_best, close_reason)``: the stop in force from the NEXT bar, the updated
    extreme and, when a recomputed breakeven / trailing level is already through this close,
    the reason to close at the next open instead (the level is then left unchanged).

    Setup F never moves.  Setup D: breakeven (entry fill +/- baseline round-trip cost) once the
    extreme has reached +1R, and a 3 x ATR trail from the extreme; the tighter wins; the stop
    never loosens."""
    long = side == LONG
    if best is None:
        best = high if long else low
    else:
        best = max(best, high) if long else min(best, low)
    if setup == SETUP_FIXED:
        return level, best, None
    new, reason = level, TRAIL_CLOSE
    one_r = abs(fill - stop_initial)
    if one_r > 0 and ((best >= fill + STOP_BREAKEVEN_TRIGGER_R * one_r) if long
                      else (best <= fill - STOP_BREAKEVEN_TRIGGER_R * one_r)):
        be = fill * (1.0 + ROUND_TRIP_COST) if long else fill * (1.0 - ROUND_TRIP_COST)
        moved = max(new, be) if long else min(new, be)
        if moved != new:
            new, reason = moved, BREAKEVEN_CLOSE
    if atr_value is not None and atr_value > 0:
        dist = STOP_TRAIL_ATR_MULT * atr_value
        trail = best - dist if long else best + dist
        moved = max(new, trail) if long else min(new, trail)
        if moved != new:
            new, reason = moved, TRAIL_CLOSE
    if new == level or not new > 0:
        return level, best, None
    through = new >= close if long else new <= close
    if through:
        return level, best, reason
    return new, best, None


def stop_on_tick(side: str, stop: float, tick: Optional[float]) -> Tuple[float, float]:
    """(trigger, hand_over) for a stop on a price grid of ``tick``.

    A long stop is hit when ``low <= stop``.  Prices live on the tick grid, so that is the same
    as ``low <= trigger`` with ``trigger`` = the stop rounded DOWN to the grid (UP for a short).
    Freqtrade rounds a long stop UP (towards price), which would trigger one tick early, so
    ``hand_over`` sits half a tick beyond ``trigger``: Freqtrade's rounding then lands exactly
    on ``trigger``.  Without a usable tick both values are the stop itself."""
    if tick is None or not tick > 0 or not stop > 0:
        return stop, stop
    long = side == LONG
    k0 = int(stop / tick)
    best_k = None
    for k in (k0 - 1, k0, k0 + 1, k0 + 2):
        v = round(k * tick, 12)
        if long and v <= stop and (best_k is None or k > best_k):
            best_k = k
        if not long and v >= stop and (best_k is None or k < best_k):
            best_k = k
    if best_k is None or best_k <= 0:
        return stop, stop
    trigger = round(best_k * tick, 12)
    hand = (best_k - 0.5) * tick if long else (best_k + 0.5) * tick
    return trigger, hand
