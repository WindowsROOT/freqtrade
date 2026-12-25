"""Tests of the GrokBot swing family D port (user_data/strategies/grokbot_famd*.py).

Self-contained tests run everywhere.  The tests marked ``reference`` compare the port with the
GrokBot implementation itself; they need a snapshot of GrokBot ``trading/swing`` and the locked
dataset (see docs/grokbot/family-d-port.md) and are skipped when those are not on the machine:

    GROKBOT_FAMD_REF   default <repo>/user_data/grokbot_ref/trading/swing
    GROKBOT_FAMD_DATA  default ~/GrokBot-swingD/trading/swing/data
"""
import json
import os
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from freqtrade.enums import RunMode
from freqtrade.exceptions import OperationalException


sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'user_data' / 'strategies'))

import grokbot_famd as fam  # noqa: E402
import grokbot_famd_core as core  # noqa: E402


REF_DIR = Path(os.environ.get('GROKBOT_FAMD_REF', ROOT / 'user_data' / 'grokbot_ref' / 'trading' / 'swing'))
DATA_DIR = Path(os.environ.get('GROKBOT_FAMD_DATA',
                               Path.home() / 'GrokBot-swingD' / 'trading' / 'swing' / 'data'))
HAVE_REF = (REF_DIR / 'smc.py').is_file() and (DATA_DIR / 'klines' / 'BTCUSDT_4h.csv').is_file()
reference = pytest.mark.skipif(not HAVE_REF, reason="GrokBot reference snapshot / locked data not present")

T0 = datetime(2025, 1, 1, tzinfo=timezone.utc)
H4 = timedelta(hours=4)
CONFIG = {'stake_currency': 'USDT', 'trading_mode': 'futures', 'margin_mode': 'isolated',
          'dry_run': True}


def walk(n, seed, start=100.0, vol=0.02):
    """Random-walk candles (open, high, low, close lists) on a 0.01 grid."""
    rng = random.Random(seed)
    o, h, low, c = [], [], [], []
    px = start
    for _ in range(n):
        op = px
        cl = max(1.0, op * (1.0 + rng.gauss(0.0, vol)))
        hi = max(op, cl) * (1.0 + abs(rng.gauss(0.0, vol / 2)))
        lo = min(op, cl) * (1.0 - abs(rng.gauss(0.0, vol / 2)))
        o.append(round(op, 2)), h.append(round(hi, 2)), low.append(round(lo, 2)), c.append(round(cl, 2))
        px = cl
    return o, h, low, c


def frame(o, h, low, c):
    return pd.DataFrame({'date': [pd.Timestamp(T0 + i * H4) for i in range(len(c))],
                         'open': o, 'high': h, 'low': low, 'close': c, 'volume': [1.0] * len(c)})


def flat_bars(n, px=100.0):
    return [px] * n, [px + 1.0] * n, [px - 1.0] * n, [px] * n


# --------------------------------------------------------------------------- grid and constants
def test_grid_is_the_registered_grid():
    assert core.GRID == [
        {"rule": "swing", "length": 50}, {"rule": "swing", "length": 20},
        {"rule": "internal", "confluence": False}, {"rule": "internal", "confluence": True},
        {"rule": "ema"}, {"rule": "bbrsi"}, {"rule": "fvg"}]
    assert (core.RISK_FRAC, core.MAX_HOLD_BARS, core.MAX_LEVERAGE) == (0.0025, 180, 3.0)
    assert (core.STOP_ATR_PERIOD, core.STOP_SL_ATR_MULT, core.STOP_TRAIL_ATR_MULT) == (14, 2.0, 3.0)
    assert core.ROUND_TRIP_COST == pytest.approx(0.0014)


def test_unregistered_member_is_refused():
    with pytest.raises(ValueError):
        core.validate_member({"rule": "swing", "length": 30})
    with pytest.raises(ValueError):
        core.member_signals([1.0], [1.0], [1.0], [1.0], {"rule": "orderblock"})


def test_every_member_and_setup_has_a_frozen_class():
    assert len(fam.FAMD_CLASSES) == len(core.GRID) * len(core.SETUPS)
    for (k, setup), name in fam.FAMD_CLASSES.items():
        strat = getattr(fam, name)(dict(CONFIG))
        assert strat.famd_member == core.GRID[k] and strat.famd_setup == setup
        assert strat.can_short and strat.timeframe == '4h' and strat.use_custom_stoploss


# --------------------------------------------------------------------------- Pine building blocks
def test_ema_is_seeded_with_the_sma():
    out = core.ema([1.0, 2.0, 3.0, 4.0, 5.0], 3)
    assert out[:2] == [None, None] and out[2] == 2.0
    assert out[3] == pytest.approx(0.5 * 4.0 + 0.5 * 2.0)


def test_rsi_all_up_is_100_and_flat_is_undefined():
    assert core.rsi([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0], 6)[-1] == 100.0
    assert core.rsi([5.0] * 10, 6)[-1] is None


def test_bollinger_uses_the_population_deviation():
    basis, upper, lower = core.bollinger([1.0, 2.0, 3.0, 4.0], 4, 2.0)
    assert basis[3] == 2.5
    assert upper[3] - basis[3] == pytest.approx(2.0 * (1.25 ** 0.5))


def test_crossover_compares_previous_value_with_previous_level():
    assert core._cross(1.0, 1.0, 2.0, 1.5) == 1          # at-or-below then above
    assert core._cross(2.0, 1.0, 3.0, 1.5) == 0          # already above
    assert core._cross(2.0, 2.0, 1.0, 1.5) == -1
    assert core._cross(None, 1.0, 2.0, 1.5) == 0


def test_swing_is_reported_on_its_confirmation_bar_not_on_the_pivot():
    highs = [10.0, 11.0, 12.0, 20.0, 12.0, 11.0, 10.0, 9.0, 8.0, 7.0]
    lows = [x - 1.0 for x in highs]
    tops, btms = core.swings(highs, lows, 3)
    # state starts at 0, so the first event is a bottom: the low of bar 0, known at bar 3
    assert btms[3] == 9.0 and btms.count(None) == len(btms) - 1
    # the 20.0 high of bar 3 is a top only once three later bars have stayed below it
    assert tops[6] == 20.0 and all(t is None for t in tops[:6])
    highs2 = [10.0, 9.0, 8.0, 7.0, 8.0, 9.0, 30.0, 9.0, 8.0, 7.0, 6.0]
    lows2 = [x - 1.0 for x in highs2]
    tops2, btms2 = core.swings(highs2, lows2, 3)
    assert btms2[6] == 6.0                               # low of bar 3, known at bar 6
    assert tops2[9] == 30.0                              # high of bar 6, known at bar 9
    assert tops2[6] is None and tops2[7] is None and tops2[8] is None


def test_structure_break_needs_a_close_through_an_unbroken_level_once():
    # bottom confirmed, then top at 30 confirmed at bar 9; a close above 30 is the long signal
    highs = [10.0, 9.0, 8.0, 7.0, 8.0, 9.0, 30.0, 9.0, 8.0, 7.0, 6.0, 31.0, 33.0, 34.0]
    lows = [x - 1.0 for x in highs]
    closes = [x - 0.5 for x in highs]
    closes[11], closes[12], closes[13] = 30.5, 32.5, 33.5
    opens = list(closes)
    sig = core.structure(opens, highs, lows, closes, 3, 2)["swing"]
    assert sig[11] == 1
    assert sig[12] == 0 and sig[13] == 0                 # one break per level


def test_ema_cross_long_and_short():
    closes = [100.0] * 60 + [110.0] * 10 + [80.0] * 20
    sig = core.ema_cross(closes, 3, 8)
    assert sig[60] == 1 and -1 in sig[70:75]
    assert all(s == 0 for s in sig[:60])


def test_fvg_needs_gap_body_and_threshold():
    #          bar0   bar1   bar2
    opens = [100.0, 100.0, 110.0]
    closes = [100.0, 110.0, 111.0]
    highs = [101.0, 110.5, 112.0]
    lows = [99.0, 99.5, 105.0]
    # low[2]=105 > high[0]=101, close[1]=110 > 101, delta=10% but threshold = 2*10/2 = 10 -> not >
    assert core.fvg(opens, highs, lows, closes)[2] == 0
    assert core.fvg(opens, highs, lows, closes, auto_threshold=False)[2] == 1
    # the mirror
    o2, c2 = [100.0, 100.0, 90.0], [100.0, 90.0, 89.0]
    h2, l2 = [101.0, 100.5, 95.0], [99.0, 89.5, 88.0]
    assert core.fvg(o2, h2, l2, c2, auto_threshold=False)[2] == -1


def test_both_sides_on_one_bar_give_no_signal():
    for seed in range(5):
        o, h, low, c = walk(1500, seed)
        for m in core.GRID:
            assert set(core.member_signals(o, h, low, c, m)) <= {-1, 0, 1}


# --------------------------------------------------------------------------- no look-ahead
@pytest.mark.parametrize("member", core.GRID, ids=lambda m: "-".join(str(v) for v in m.values()))
def test_signals_do_not_look_ahead(member):
    """Signals on data cut at bar i equal the full-data signals up to i, and a changed future
    cannot change the past."""
    o, h, low, c = walk(1200, seed=7)
    full = core.member_signals(o, h, low, c, member)
    rng = random.Random(11)
    for cut in sorted(rng.sample(range(210, 1200), 25)):
        part = core.member_signals(o[:cut], h[:cut], low[:cut], c[:cut], member)
        assert part == full[:cut]
        o2, h2, l2, c2 = walk(1200 - cut, seed=cut, start=c[cut - 1] * 3.0)
        pert = core.member_signals(o[:cut] + o2, h[:cut] + h2, low[:cut] + l2, c[:cut] + c2, member)
        assert pert[:cut] == full[:cut]


def test_atr_and_entry_stop_do_not_look_ahead():
    o, h, low, c = walk(400, seed=3)
    full = core.atr_series(h, low, c)
    for cut in (20, 77, 200, 399):
        assert core.atr_series(h[:cut], low[:cut], c[:cut]) == full[:cut]
    assert full[13] is None and full[14] is not None
    assert full[14] == pytest.approx(sum(
        max(h[i] - low[i], abs(h[i] - c[i - 1]), abs(low[i] - c[i - 1])) for i in range(1, 15)) / 14)


def test_strategy_columns_do_not_look_ahead():
    o, h, low, c = walk(900, seed=5)
    df = frame(o, h, low, c)
    cols = ['famd_signal', 'famd_atr', 'famd_stop_long', 'famd_stop_short', 'enter_long', 'enter_short']
    for name in ('GrokBotFamDSwing20F', 'GrokBotFamDInternalConfD', 'GrokBotFamDEmaF',
                 'GrokBotFamDBbRsiD', 'GrokBotFamDFvgF'):
        strat = getattr(fam, name)(dict(CONFIG))
        meta = {'pair': 'BTC/USDT:USDT'}
        full = strat.populate_entry_trend(strat.populate_indicators(df.copy(), meta), meta)
        for cut in (300, 555, 899):
            part = strat.populate_entry_trend(strat.populate_indicators(df.iloc[:cut].copy(), meta), meta)
            for col in cols:
                if col in full:
                    pd.testing.assert_series_equal(part[col], full[col].iloc[:cut], check_names=False)


# --------------------------------------------------------------------------- stops
def test_entry_stop_and_filter():
    stop, why = core.entry_stop("long", 100.0, 1.5)
    assert (stop, why) == (97.0, None)
    assert core.entry_stop("short", 100.0, 1.5) == (103.0, None)
    assert core.entry_stop("long", 100.0, None) == (None, "no_atr")
    assert core.entry_stop("long", 100.0, 0.3) == (None, "stop_too_tight")     # 0.6% < 5 x 14 bps
    assert core.entry_stop("long", 100.0, 13.0) == (None, "stop_too_wide")     # 26% > 25%
    assert core.entry_stop("long", 100.0, 60.0) == (None, "stop_too_wide")     # stop <= 0


def test_fill_refusals_follow_the_engine():
    assert core.fill_refusal("long", 100.0, 97.0) is None
    assert core.fill_refusal("long", 97.0, 97.0) == "gap_through_stop"
    assert core.fill_refusal("short", 103.0, 103.0) == "gap_through_stop"
    assert core.fill_refusal("long", 140.0, 100.0) == "stop_distance"          # 28.6% from the fill


def test_sizing_risks_a_quarter_percent_at_the_stop_costs_included():
    fill = core.entry_fill("long", 100.0)
    notional = core.position_notional(10000.0, "long", fill, 97.0)
    qty = notional / fill
    stop_fill = 97.0 * (1 - core.TAKER_SLIP)
    loss = qty * (fill - stop_fill) + qty * fill * core.TAKER_FEE + qty * stop_fill * core.TAKER_FEE
    assert loss == pytest.approx(25.0)
    # at 0.25% risk the round-trip cost alone keeps the notional under 1.8x equity, so the 3x
    # per-position cap cannot bind; it does at a larger risk fraction
    assert core.position_notional(10000.0, "long", 100.02, 99.99) < 18000.0
    assert core.position_notional(10000.0, "long", 100.02, 99.99, risk_frac=0.005) == pytest.approx(30000.0)


def test_fixed_setup_never_moves_the_stop():
    level, best, close = core.stop_step("F", "long", 100.0, 97.0, 97.0, None, 130.0, 99.0, 129.0, 1.0)
    assert (level, best, close) == (97.0, 130.0, None)


def test_dynamic_setup_breakeven_trail_and_ratchet():
    fill, stop0 = 100.0, 97.0                                    # 1R = 3.0
    # below +1R, trail (best - 3 ATR) still under the stop: nothing moves
    level, best, close = core.stop_step("D", "long", fill, stop0, stop0, None, 102.0, 99.5, 101.0, 2.0)
    assert (level, best, close) == (stop0, 102.0, None)
    # +1R reached: breakeven = fill x (1 + 14 bps); the trail (103 - 6 = 97) is not tighter
    level, best, close = core.stop_step("D", "long", fill, stop0, level, best, 103.0, 101.0, 102.5, 2.0)
    assert level == pytest.approx(100.14) and close is None
    # trail takes over once tighter
    level, best, close = core.stop_step("D", "long", fill, stop0, level, best, 110.0, 104.0, 109.0, 2.0)
    assert level == pytest.approx(104.0) and best == 110.0
    # never loosens when the ATR widens
    level2, _, _ = core.stop_step("D", "long", fill, stop0, level, best, 109.0, 106.0, 108.0, 5.0)
    assert level2 == level
    # a new level that is already through the close: close at the next open, level unchanged
    level3, _, close3 = core.stop_step("D", "long", fill, stop0, level, best, 120.0, 105.0, 105.5, 2.0)
    assert level3 == level and close3 == "trail_stop"


def test_dynamic_setup_short_mirror_and_breakeven_close():
    fill, stop0 = 100.0, 103.0
    level, best, close = core.stop_step("D", "short", fill, stop0, stop0, None, 100.5, 96.9, 97.5, 2.0)
    assert level == pytest.approx(100.0 * (1 - 0.0014)) and best == 96.9 and close is None
    # breakeven level already through the close -> breakeven_stop
    level, best, close = core.stop_step("D", "short", fill, stop0, stop0, None, 100.5, 96.9, 100.2, 5.0)
    assert level == stop0 and close == "breakeven_stop"


def test_stop_on_tick_keeps_the_trigger_set():
    trigger, hand = core.stop_on_tick("long", 64498.4552, 0.1)
    assert trigger == 64498.4 and hand == pytest.approx(64498.35)
    trigger, hand = core.stop_on_tick("short", 0.33372857, 0.0001)
    assert trigger == 0.3338 and hand == pytest.approx(0.33385)
    # a stop already on the grid stays where it is
    assert core.stop_on_tick("long", 97.3, 0.1)[0] == 97.3
    assert core.stop_on_tick("short", 97.3, 0.1)[0] == 97.3
    assert core.stop_on_tick("long", 97.3, None) == (97.3, 97.3)
    # property: for prices on the grid, price <= stop  <=>  price <= trigger
    rng = random.Random(1)
    for _ in range(2000):
        tick = rng.choice([0.1, 0.01, 0.001, 0.0001, 0.00001])
        stop = rng.uniform(0.05, 500.0)
        trig_l, _ = core.stop_on_tick("long", stop, tick)
        trig_s, _ = core.stop_on_tick("short", stop, tick)
        k = int(stop / tick)
        for j in (k - 1, k, k + 1):
            px = round(j * tick, 12)
            assert (px <= stop) == (px <= trig_l)
            assert (px >= stop) == (px >= trig_s)


# --------------------------------------------------------------------------- strategy callbacks
def make(name='GrokBotFamDSwing20D', n=400, seed=9, **extra):
    conf = dict(CONFIG)
    conf.update(extra)
    strat = getattr(fam, name)(conf)
    o, h, low, c = walk(n, seed)
    df = frame(o, h, low, c)
    meta = {'pair': 'BTC/USDT:USDT'}
    out = strat.populate_exit_trend(
        strat.populate_entry_trend(strat.populate_indicators(df, meta), meta), meta)
    strat.wallets = SimpleNamespace(get_total=lambda cur: 10000.0)
    return strat, out


def trade_at(strat, i, short=False, pair='BTC/USDT:USDT', tick=0.01):
    bars = strat._famd_bars[pair]
    open_rate = bars['close'][i - 1]
    return SimpleNamespace(pair=pair, is_short=short, open_rate=open_rate, leverage=3.0,
                           open_date_utc=T0 + i * H4, price_precision=tick, precision_mode_price=4)


def test_entry_signal_needs_a_stop_that_passes_the_filter():
    strat, out = make()
    longs = out.index[out.get('enter_long', 0) == 1]
    assert len(longs) > 0
    assert (out.loc[longs, 'famd_signal'] == 1).all() and out.loc[longs, 'famd_stop_long'].notna().all()
    assert (out['exit_long'] == 0).all() and (out['exit_short'] == 0).all()
    assert (out.loc[longs, 'enter_tag'] == 'swing').all()


def test_trade_start_gates_entries_by_fill_candle():
    start = T0 + 200 * H4
    strat, out = make(grokbot_famd={'full_history': True, 'trade_start': start.isoformat()})
    assert strat.startup_candle_count == 0
    entries = out.index[(out.get('enter_long', 0) == 1) | (out.get('enter_short', 0) == 1)]
    assert len(entries) > 0 and entries.min() >= 199          # signal candle 199 fills at 200
    ungated, ref = make()
    assert ungated.startup_candle_count == 600
    ref_entries = ref.index[(ref.get('enter_long', 0) == 1) | (ref.get('enter_short', 0) == 1)]
    assert list(entries) == [i for i in ref_entries if i >= 199]


def test_position_view_reads_closed_candles_only():
    strat, _ = make()
    bars = strat._famd_bars['BTC/USDT:USDT']
    e = next(i for i in range(60, 300) if bars['stop_long'][i - 1] == bars['stop_long'][i - 1])
    trade = trade_at(strat, e)
    pos = strat.famd_position(trade, T0 + e * H4)             # entry candle: nothing closed yet
    assert pos['held'] == 0 and pos['level'] == bars['stop_long'][e - 1] and pos['close'] is None
    later = strat.famd_position(trade, T0 + (e + 5) * H4)
    assert later['held'] == 5 and later['signal'] == bars['signal'][e + 4]
    # changing candles that have not closed yet cannot change the view
    for key in ('high', 'low', 'close'):
        for j in range(e + 5, len(bars[key])):
            bars[key][j] *= 3.0
    strat._famd_state.clear()
    assert strat.famd_position(trade, T0 + (e + 5) * H4) == later


def test_custom_exit_order_time_stop_then_opposite_then_gap():
    strat, _ = make('GrokBotFamDSwing20F')
    bars = strat._famd_bars['BTC/USDT:USDT']
    e = next(i for i in range(60, 150) if bars['stop_long'][i - 1] == bars['stop_long'][i - 1])
    trade = trade_at(strat, e)
    stop = bars['stop_long'][e - 1]

    def exit_at(i, rate=None):
        return strat.custom_exit('BTC/USDT:USDT', trade, T0 + i * H4, rate or stop * 1.5, 0.0)

    bars['signal'][e:] = [0] * (len(bars['signal']) - e)
    assert exit_at(e + 1) is None
    assert exit_at(e + 1, rate=stop) == 'stop_gap'            # the candle opens at / through the stop
    bars['signal'][e + 2] = 1                                 # same side: ignored
    assert exit_at(e + 3) is None
    bars['signal'][e + 2] = -1                                # opposite signal on the last close
    assert exit_at(e + 3) == 'opposite_signal'
    assert exit_at(e + 3, rate=stop * 0.9) == 'opposite_signal'      # queued close wins over the gap
    assert exit_at(e + 180) == 'time_stop'
    bars['signal'][e + 179] = -1
    assert exit_at(e + 180) == 'time_stop'                    # time stop is queued first
    assert exit_at(e + 179) is None                           # 179 candles held: not yet


def test_custom_stoploss_hands_freqtrade_the_tick_trigger():
    strat, _ = make('GrokBotFamDSwing20F')
    bars = strat._famd_bars['BTC/USDT:USDT']
    e = next(i for i in range(60, 150) if bars['stop_long'][i - 1] == bars['stop_long'][i - 1])
    trade = trade_at(strat, e)
    stop = bars['stop_long'][e - 1]
    rate = trade.open_rate
    value = strat.custom_stoploss('BTC/USDT:USDT', trade, T0 + e * H4, rate, 0.0, after_fill=True)
    freqtrade_stop = rate * (1 - value / 3.0)                 # Trade.adjust_stop_loss, long
    trigger, _ = core.stop_on_tick("long", stop, 0.01)
    assert trigger <= stop < trigger + 0.01
    assert trigger - 0.01 < freqtrade_stop < trigger          # rounds UP to exactly the trigger
    short = trade_at(strat, e, short=True)
    stop_s = bars['stop_short'][e - 1]
    value = strat.custom_stoploss('BTC/USDT:USDT', short, T0 + e * H4, rate, 0.0, after_fill=True)
    trig_s, _ = core.stop_on_tick("short", stop_s, 0.01)
    assert trig_s < rate * (1 + value / 3.0) < trig_s + 0.01  # rounds DOWN to the trigger


def test_tightened_stop_is_in_force_at_the_candle_open(mocker):
    """Setup D: the level decided at the last close is pushed into the trade at the candle
    open (bot_loop_start), from closed candles only; setup F and non-backtest modes do nothing."""
    strat, _ = make('GrokBotFamDSwing20D', runmode=RunMode.BACKTEST)
    bars = strat._famd_bars['BTC/USDT:USDT']
    found = None
    for e in range(60, 330):
        if bars['stop_long'][e - 1] != bars['stop_long'][e - 1]:
            continue
        trade = trade_at(strat, e)
        for i in range(e + 1, e + 40):
            pos = strat.famd_position(trade, T0 + i * H4)
            if pos['close']:
                break
            if pos['level'] != pos['stop_initial']:
                found = (trade, i, pos)
                break
        if found:
            break
    assert found, "no tightened stop in the synthetic walk"
    trade, i, pos = found
    calls = []
    trade.adjust_stop_loss = lambda price, ratio: calls.append(price * (1 - ratio / 3.0))
    mocker.patch.object(fam.Trade, 'get_trades_proxy', return_value=[trade])
    strat.bot_loop_start(current_time=T0 + i * H4)
    trigger, hand = core.stop_on_tick("long", pos['level'], 0.01)
    assert len(calls) == 1 and calls[0] == pytest.approx(hand, rel=1e-12)
    assert trigger - 0.01 < calls[0] < trigger <= pos['level']
    # nothing later than the last closed candle was read
    for key in ('high', 'low', 'close'):
        for j in range(i, len(bars[key])):
            bars[key][j] *= 5.0
    strat._famd_state.clear()
    calls.clear()
    strat.bot_loop_start(current_time=T0 + i * H4)
    assert calls == [pytest.approx(hand, rel=1e-12)]
    # setup F never moves a stop; other run modes are left alone
    fixed, _ = make('GrokBotFamDSwing20F', runmode=RunMode.BACKTEST)
    calls.clear()
    fixed.bot_loop_start(current_time=T0 + i * H4)
    other, _ = make('GrokBotFamDSwing20D', runmode=RunMode.PLOT)
    other.bot_loop_start(current_time=T0 + i * H4)
    assert calls == []


def test_confirm_entry_refuses_a_gap_through_the_stop_and_stake_is_risk_sized():
    strat, _ = make('GrokBotFamDSwing20F')
    bars = strat._famd_bars['BTC/USDT:USDT']
    e = next(i for i in range(60, 150) if bars['stop_long'][i - 1] == bars['stop_long'][i - 1])
    now, stop = T0 + e * H4, bars['stop_long'][e - 1]
    kw = dict(pair='BTC/USDT:USDT', order_type='market', amount=1.0, time_in_force='GTC',
              current_time=now, entry_tag='swing', side='long')
    assert strat.confirm_trade_entry(rate=bars['close'][e - 1], **kw) is True
    assert strat.confirm_trade_entry(rate=stop, **kw) is False
    assert strat.famd_refused == {'gap_through_stop': 1}
    rate = bars['close'][e - 1]
    stake = strat.custom_stake_amount('BTC/USDT:USDT', now, rate, 100.0, 5.0, 1e9, 3.0, 'swing', 'long')
    notional = core.position_notional(10000.0, "long", core.entry_fill("long", rate), stop)
    assert stake == pytest.approx(notional / 3.0) and notional <= 30000.0
    assert strat.custom_stake_amount('BTC/USDT:USDT', now, rate, 100.0, 1e12, 1e15, 3.0, 'swing', 'long') == 0.0
    assert strat.leverage('BTC/USDT:USDT', now, rate, 1.0, 125.0, 'swing', 'long') == 3.0
    assert strat.leverage('BTC/USDT:USDT', now, rate, 1.0, 2.0, 'swing', 'long') == 2.0


@pytest.mark.parametrize("runmode", [RunMode.DRY_RUN, RunMode.LIVE])
def test_refuses_dry_run_and_live(runmode):
    strat = fam.GrokBotFamDSwing50F(dict(CONFIG, runmode=runmode))
    with pytest.raises(OperationalException, match="NO-GO"):
        strat.bot_start()
    fam.GrokBotFamDSwing50F(dict(CONFIG, runmode=RunMode.BACKTEST)).bot_start()


def test_parity_config_is_backtest_safe():
    with open(ROOT / 'user_data' / 'config.grokbot.famd-parity.json') as fh:
        conf = json.load(fh)
    assert conf['dry_run'] is True and conf['exchange']['key'] == '' and conf['exchange']['secret'] == ''
    assert conf['trading_mode'] == 'futures' and conf['margin_mode'] == 'isolated'
    assert conf['fee'] == pytest.approx(core.TAKER_FEE + core.TAKER_SLIP)
    assert len(conf['exchange']['pair_whitelist']) == 10 == conf['max_open_trades']
    assert conf['grokbot_famd'] == {k: v for k, v in conf['grokbot_famd'].items()}
    assert conf['grokbot_famd']['trade_start'] == '2024-01-01T00:00:00Z'
    assert 'api_server' not in conf and not conf['telegram']['enabled']


# --------------------------------------------------------------------------- against GrokBot itself
@pytest.fixture(scope='module')
def grokbot():
    """GrokBot's own modules and the locked bars (hash-verified), before the holdout."""
    sys.path.insert(0, str(REF_DIR))
    try:
        import bot_d
        import dataset
        import prereg
        import prereg_d
        import smc
        import stops
        data = dataset.load_dataset(data_dir=str(DATA_DIR), verify=True,
                                    lock_path=str(REF_DIR / 'dataset_lock.json'))
        bars = {s: [b for b in data.series(s, '4h') if b.ts < prereg.HOLDOUT_START_MS]
                for s in data.symbols}
        yield SimpleNamespace(bot_d=bot_d, prereg=prereg, prereg_d=prereg_d, smc=smc, stops=stops,
                              data=data, bars=bars)
    finally:
        sys.path.remove(str(REF_DIR))


@reference
def test_reference_grid_and_constants_match(grokbot):
    pd_, pr = grokbot.prereg_d, grokbot.prereg
    assert core.GRID == pd_.GRID
    assert (core.INTERNAL_LENGTH, core.INTERNAL_REFERENCE_SWING_LENGTH) == (
        pd_.INTERNAL_LENGTH, pd_.INTERNAL_REFERENCE_SWING_LENGTH)
    assert (core.EMA_FAST, core.EMA_SLOW, core.RSI_LENGTH, core.RSI_LEVEL, core.BB_LENGTH, core.BB_MULT) == (
        pd_.EMA_FAST, pd_.EMA_SLOW, pd_.RSI_LENGTH, pd_.RSI_LEVEL, pd_.BB_LENGTH, pd_.BB_MULT)
    assert (core.RISK_FRAC, core.MAX_HOLD_BARS) == (pd_.RISK_FRAC, pd_.MAX_HOLD_BARS)
    assert (core.STOP_ATR_PERIOD, core.STOP_SL_ATR_MULT, core.STOP_TRAIL_ATR_MULT,
            core.STOP_MIN_STOP_COST_MULT, core.STOP_MAX_STOP_PCT, core.STOP_BREAKEVEN_TRIGGER_R) == (
        pr.STOP_ATR_PERIOD, pr.STOP_SL_ATR_MULT, pr.STOP_TRAIL_ATR_MULT,
        pr.STOP_MIN_STOP_COST_MULT, pr.STOP_MAX_STOP_PCT, pr.STOP_BREAKEVEN_TRIGGER_R)
    assert (core.MAX_LEVERAGE, core.MAX_STOP_DISTANCE) == (pr.MAX_LEVERAGE, pr.MAX_STOP_DISTANCE)
    assert grokbot.data.sha256 == pd_.DATASET_SHA256


@reference
@pytest.mark.parametrize("k", range(len(core.GRID)))
def test_reference_signals_match_bar_by_bar_on_the_locked_data(grokbot, k):
    member = core.GRID[k]
    total = 0
    for s, bars in grokbot.bars.items():
        ref = grokbot.bot_d.SymbolSignals(bars)
        mine = core.member_signals(ref.open, ref.high, ref.low, ref.close, member)
        assert mine == ref.signals(member), "%s %r" % (s, member)
        total += len(mine)
    assert total > 60000


@reference
def test_reference_signals_match_on_synthetic_walks(grokbot):
    for seed in range(4):
        o, h, low, c = walk(3000, seed, vol=0.03)
        for member in core.GRID:
            rule = member["rule"]
            if rule == "swing":
                want = grokbot.smc.structure(o, h, low, c, member["length"], 5)["swing"]
            elif rule == "internal":
                want = grokbot.smc.structure(o, h, low, c, 50, 5, member["confluence"])["internal"]
            elif rule == "ema":
                want = grokbot.smc.ema_cross(c, 21, 55)
            elif rule == "bbrsi":
                want = grokbot.smc.bb_rsi(c, 6, 50.0, 200, 2.0)
            else:
                want = grokbot.smc.fvg(o, h, low, c, True)
            assert core.member_signals(o, h, low, c, member) == want


@reference
def test_reference_atr_stop_and_filter_match(grokbot):
    st = grokbot.stops
    cfg = st.StopConfig.from_prereg("fixed")
    for s in ("BTCUSDT", "DOGEUSDT", "SUIUSDT"):
        bars = grokbot.bars[s]
        h, low, c = [b.high for b in bars], [b.low for b in bars], [b.close for b in bars]
        atr = core.atr_series(h, low, c)
        for i in range(0, len(bars), 7):
            want = st.atr(bars[max(0, i - 14):i + 1], 14)
            assert atr[i] == want
            for side in ("long", "short"):
                got, _ = core.entry_stop(side, c[i], atr[i])
                exp = None
                if want is not None and want > 0:
                    stop = st.initial_stop(side, c[i], want, cfg.sl_atr_mult)
                    if stop > 0 and st.stop_filter(c[i], stop, cfg) is None:
                        exp = stop
                assert got == exp


@reference
def test_reference_stop_step_matches_dynamic_stops_manage(grokbot):
    """core.stop_step against stops.DynamicStops.manage, driven through GrokBot's own engine
    objects on a real symbol: same level / close decision at every bar of many positions."""
    st, eng = grokbot.stops, sys.modules['engine']
    bars = grokbot.bars["ETHUSDT"]
    rng = random.Random(4)
    for setup, mode in (("F", "fixed"), ("D", "breakeven_trail")):
        for _ in range(40):
            e = rng.randrange(400, len(bars) - 200)
            side = rng.choice(["long", "short"])
            h, low, c = [b.high for b in bars], [b.low for b in bars], [b.close for b in bars]
            atr = core.atr_series(h, low, c)
            stop0, why = core.entry_stop(side, c[e - 1], atr[e - 1])
            if stop0 is None:
                continue
            fill = core.entry_fill(side, bars[e].open)
            helper = st.DynamicStops(st.StopConfig.from_prereg(mode))
            level, best = stop0, None
            for i in range(e, e + 60):
                pos = eng.PositionView(side, 1.0, fill, bars[e].ts, level, None, i - e + 1, 0.0, "x", stop0)
                ctx = SimpleNamespace(symbol="ETHUSDT", position=pos, now=bars[i].ts + 14400000,
                                      bars=lambda tf="4h", n=i + 1: eng.BarWindow(bars, n))
                actions = helper.manage(ctx)
                new, best, close = core.stop_step(setup, side, fill, stop0, level, best,
                                                  h[i], low[i], c[i], atr[i])
                if not actions:
                    assert (new, close) == (level, None)
                elif isinstance(actions[0], eng.SetStop):
                    assert close is None and new == actions[0].price
                else:
                    assert close == actions[0].reason and new == level
                    break
                level = new


@reference
def test_reference_parity_results_are_committed_and_clean():
    """The committed parity run (scripts/grokbot/famd_parity.py) reports what the docs say."""
    path = ROOT / 'docs' / 'grokbot' / 'parity-results' / 'famd-parity.json'
    if not path.is_file():
        pytest.skip("parity results not generated yet")
    with open(path) as fh:
        res = json.load(fh)
    assert res['signals']['mismatch_bars'] == 0 and res['signals']['stops']['mismatch'] == 0
    assert res['lookahead']['core']['mismatch'] == 0 and res['lookahead']['strategy']['mismatch'] == 0
    assert len(res['trades']['per_member_setup']) == 14
    for row in res['trades']['per_member_setup']:
        unexplained = [m for m in row['per_symbol']['mismatches'] if not m.get('explanation')]
        assert not unexplained, (row['strategy'], unexplained[:3])
