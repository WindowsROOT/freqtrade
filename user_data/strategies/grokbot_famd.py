"""GrokBot swing family D ("SMC+PA+BB [WindowsROOT]", GrokBot PR #33, verdict NO-GO) as
Freqtrade strategies.  PARITY PORT - BACKTEST ONLY.  DO NOT PAPER OR LIVE TRADE.

What is ported (pre-registration ``docs/research/swing-family-d-preregistration.md``):

* entries: the seven registered grid members (``grokbot_famd_core.GRID``), one rule each, on
  closed 4h candles; a signal at a candle close fills at the next candle's open;
* long AND short (futures, isolated, 3x cap), as registered;
* exits: ATR stop (setup F fixed / setup D breakeven + trail), opposite signal of the same rule
  (close and reverse at the same open), time stop after 180 candles, and the two "level
  already through the market" closes of setup D (``trail_stop`` / ``breakeven_stop``).
  No take-profit;
* sizing: 0.25% of equity at the stop, fees and stop slippage inside the budget.

What is NOT ported: GrokBot's portfolio rules that need the engine's own equity path (2.5%
daily kill-switch, the pre-entry daily risk budget, the 3x portfolio gross cap).  See
``docs/grokbot/family-d-port.md`` for how parity is measured without them.

Fill model: GrokBot charges 5 bps taker fee + 2 bps slippage per side.  Freqtrade has no
slippage setting, so the parity config charges ``fee = 0.0007`` and this file adds the slippage
back wherever GrokBot compares against a fill price (breakeven, 1R, sizing, fill refusals).

Choosing a member: use one of the frozen subclasses at the bottom (``GrokBotFamDSwing50F`` ...).
"""
import bisect
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pandas import DataFrame, Timedelta

from freqtrade.enums import RunMode
from freqtrade.exceptions import OperationalException
from freqtrade.exchange import timeframe_to_prev_date, timeframe_to_seconds
from freqtrade.persistence import Trade
from freqtrade.strategy import IStrategy, stoploss_from_absolute

import grokbot_famd_core as core


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _nan_to_none(x: float) -> Optional[float]:
    return None if x != x else x


class GrokBotFamD(IStrategy):
    """Family D base.  The class attributes select the registered grid member and stop setup."""

    INTERFACE_VERSION = 3
    can_short = True

    # ---- registered member and setup (overridden by the frozen subclasses) ----
    famd_rule = core.RULE_SWING
    famd_length: Optional[int] = 50
    famd_confluence: Optional[bool] = None
    famd_setup = core.SETUP_FIXED

    timeframe = '4h'
    # BB 200 + swing 50 + EMA 55 warm-up.  The GrokBot study computes every indicator from the
    # first bar of its dataset (2023-01-01); the parity config does the same through
    # ``grokbot_famd.full_history`` (see __init__).  600 candles is the fallback for other runs;
    # the FVG threshold is a running mean since the first loaded candle and never fully forgets it.
    startup_candle_count = 600
    process_only_new_candles = True

    # Exits: the stop is handed to Freqtrade through custom_stoploss, everything else goes
    # through custom_exit.  No ROI target (the study has no take-profit).
    stoploss = -0.99
    trailing_stop = False
    use_custom_stoploss = True
    minimal_roi = {"0": 100.0}
    use_exit_signal = True
    exit_profit_only = False
    position_adjustment_enable = False

    order_types = {'entry': 'market', 'exit': 'market', 'stoploss': 'market',
                   'stoploss_on_exchange': False}

    def __init__(self, config: dict) -> None:
        super().__init__(config)
        self.famd_member = core.member_from(self.famd_rule, self.famd_length, self.famd_confluence)
        if self.famd_setup not in core.SETUPS:
            raise OperationalException("famd_setup must be one of %s" % ", ".join(core.SETUPS))
        opts = (config or {}).get('grokbot_famd') or {}
        # full_history: indicators start at the first candle of the data (the study's rule) and
        # no candle is dropped as "startup"; trade_start gates the entries instead.
        if opts.get('full_history'):
            self.startup_candle_count = 0
        start = opts.get('trade_start')
        self.famd_trade_start: Optional[datetime] = (
            _utc(datetime.fromisoformat(str(start).replace('Z', '+00:00'))) if start else None)
        self._famd_bars: Dict[str, Dict[str, list]] = {}
        self._famd_state: Dict[tuple, Dict[str, Any]] = {}
        self.famd_refused: Dict[str, int] = {}

    def bot_start(self, **kwargs) -> None:
        runmode = self.config.get('runmode')
        if runmode in (RunMode.LIVE, RunMode.DRY_RUN):
            raise OperationalException(
                "GrokBot family D is a parity port of a NO-GO study (GrokBot PR #33): "
                "backtest and analysis only, never dry-run or live.")

    # ------------------------------------------------------------------ signals

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        o = dataframe['open'].tolist()
        h = dataframe['high'].tolist()
        low = dataframe['low'].tolist()
        c = dataframe['close'].tolist()
        sig = core.member_signals(o, h, low, c, self.famd_member)
        atr = core.atr_series(h, low, c)
        nan = float('nan')
        stop_long: List[float] = []
        stop_short: List[float] = []
        for i in range(len(c)):
            sl, _ = core.entry_stop(core.LONG, c[i], atr[i])
            ss, _ = core.entry_stop(core.SHORT, c[i], atr[i])
            stop_long.append(nan if sl is None else sl)
            stop_short.append(nan if ss is None else ss)
        dataframe['famd_signal'] = sig
        dataframe['famd_atr'] = [nan if a is None else a for a in atr]
        dataframe['famd_stop_long'] = stop_long
        dataframe['famd_stop_short'] = stop_short
        # Candle store for the callbacks, keyed by candle OPEN time (seconds).  A callback for
        # the candle that opens at T only ever reads candles that opened before T.
        self._famd_bars[metadata['pair']] = {
            'ts': [int(t.timestamp()) for t in dataframe['date']],
            'high': h, 'low': low, 'close': c, 'atr': atr, 'signal': sig,
            'stop_long': stop_long, 'stop_short': stop_short,
        }
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        long = (dataframe['famd_signal'] == 1) & dataframe['famd_stop_long'].notna()
        short = (dataframe['famd_signal'] == -1) & dataframe['famd_stop_short'].notna()
        if self.famd_trade_start is not None:
            # a signal at the close of candle i fills at the open of candle i + 1
            step = Timedelta(seconds=timeframe_to_seconds(self.timeframe))
            tradable = (dataframe['date'] + step) >= self.famd_trade_start
            long, short = long & tradable, short & tradable
        dataframe.loc[long, ['enter_long', 'enter_tag']] = (1, self.famd_rule)
        dataframe.loc[short, ['enter_short', 'enter_tag']] = (1, self.famd_rule)
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # Every exit goes through custom_exit(): the opposite signal must close the position
        # even when the stop filter drops the reverse entry, and the reasons need an order.
        dataframe['exit_long'] = 0
        dataframe['exit_short'] = 0
        return dataframe

    # ------------------------------------------------------------------ helpers

    def _candle_ts(self, current_time: datetime) -> int:
        """Open time (seconds) of the candle ``current_time`` is in."""
        return int(timeframe_to_prev_date(self.timeframe, _utc(current_time)).timestamp())

    def _last_closed(self, pair: str, current_time: datetime) -> Optional[int]:
        """Index of the candle that closed right before the candle ``current_time`` is in, or
        None when it is missing (stale data: no decision)."""
        bars = self._famd_bars.get(pair)
        if not bars:
            return None
        now = self._candle_ts(current_time)
        i = bisect.bisect_left(bars['ts'], now) - 1
        if i < 0 or bars['ts'][i] != now - timeframe_to_seconds(self.timeframe):
            return None
        return i

    def famd_position(self, trade: Trade, current_time: datetime) -> Optional[Dict[str, Any]]:
        """The study's view of an open position at the open of the current candle:

        ``level``   stop in force during the current candle (decided at earlier closes only);
        ``close``   reason when the last close decided to exit at this open, else None;
        ``held``    closed candles since the entry candle (the entry candle included);
        ``signal``  the rule's signal on the last closed candle.

        Rebuilt from the candle store, so it needs no persistence: the entry candle is the one
        the trade opened in, the initial stop comes from the candle before it."""
        pair = trade.pair
        bars = self._famd_bars.get(pair)
        last = self._last_closed(pair, current_time)
        if bars is None or last is None:
            return None
        ts = bars['ts']
        entry_ts = self._candle_ts(trade.open_date_utc)
        e = bisect.bisect_left(ts, entry_ts)
        if e >= len(ts) or ts[e] != entry_ts or e == 0 or e > last + 1:
            return None
        side = core.SHORT if trade.is_short else core.LONG
        key = (pair, entry_ts, side)
        st = self._famd_state.get(key)
        if st is None or st['done'] > last:
            stop0 = _nan_to_none((bars['stop_short'] if trade.is_short else bars['stop_long'])[e - 1])
            if stop0 is None:
                return None
            st = {'done': e - 1, 'stop_initial': stop0, 'level': stop0, 'best': None, 'close': None,
                  'fill': core.entry_fill(side, float(trade.open_rate))}
            self._famd_state = {k: v for k, v in self._famd_state.items() if k[0] != pair}
            self._famd_state[key] = st
        while st['done'] < last and st['close'] is None:
            i = st['done'] + 1
            st['level'], st['best'], st['close'] = core.stop_step(
                self.famd_setup, side, st['fill'], st['stop_initial'], st['level'], st['best'],
                bars['high'][i], bars['low'][i], bars['close'][i], bars['atr'][i])
            st['done'] = i
        return {'side': side, 'level': st['level'], 'stop_initial': st['stop_initial'],
                'close': st['close'],
                'held': last - e + 1, 'signal': bars['signal'][last]}

    # ------------------------------------------------------------------ callbacks

    def leverage(self, pair: str, current_time: datetime, current_rate: float,
                 proposed_leverage: float, max_leverage: float, entry_tag: Optional[str],
                 side: str, **kwargs) -> float:
        return max(1.0, min(core.MAX_LEVERAGE, float(max_leverage)))

    def _signal_stop(self, pair: str, current_time: datetime, side: str) -> Optional[float]:
        last = self._last_closed(pair, current_time)
        if last is None:
            return None
        bars = self._famd_bars[pair]
        return _nan_to_none((bars['stop_long'] if side == core.LONG else bars['stop_short'])[last])

    def custom_stake_amount(self, pair: str, current_time: datetime, current_rate: float,
                            proposed_stake: float, min_stake: Optional[float], max_stake: float,
                            leverage: float, entry_tag: Optional[str], side: str,
                            **kwargs) -> float:
        stop = self._signal_stop(pair, current_time, side)
        if stop is None:
            return 0.0
        equity = float(self.wallets.get_total(self.config['stake_currency']))
        notional = core.position_notional(equity, side, core.entry_fill(side, current_rate), stop)
        stake = notional / (leverage or 1.0)
        if min_stake is not None and stake < min_stake:
            return 0.0                      # never risk more than the budget to reach a minimum
        return min(stake, max_stake)

    def confirm_trade_entry(self, pair: str, order_type: str, amount: float, rate: float,
                            time_in_force: str, current_time: datetime, entry_tag: Optional[str],
                            side: str, **kwargs) -> bool:
        stop = self._signal_stop(pair, current_time, side)
        why = "no_stop" if stop is None else core.fill_refusal(side, rate, stop)
        if why:
            self.famd_refused[why] = self.famd_refused.get(why, 0) + 1
            return False
        return True

    def _hand_over(self, trade: Trade, side: str, level: float) -> float:
        """The stop price to hand to Freqtrade so that its tick rounding lands on the trigger."""
        tick = trade.price_precision
        if tick is not None and trade.precision_mode_price != 4:      # decimal places -> tick
            tick = 10.0 ** -int(tick)
        return core.stop_on_tick(side, level, tick)[1]

    def bot_loop_start(self, current_time: Optional[datetime] = None, **kwargs) -> None:
        """Put the stop decided at the last close in force BEFORE the new candle is checked.

        Freqtrade only asks custom_stoploss() while the candle has not reached the stop it
        already holds.  A candle that runs through both the old and the tightened level would
        then fill at the OLD one, one candle late for the level (17% of setup D's stop exits in
        the first parity run).  The study's rule is "decided at the close, in force from the
        next bar", so the level is moved here, at the candle open, from closed candles only."""
        if current_time is None or self.famd_setup == core.SETUP_FIXED:
            return
        if self.config.get('runmode') not in (RunMode.BACKTEST, RunMode.HYPEROPT):
            return
        for trade in Trade.get_trades_proxy(is_open=True):
            pos = self.famd_position(trade, current_time)
            if pos is None or pos['held'] < 1 or pos['level'] == pos['stop_initial']:
                continue
            hand = self._hand_over(trade, pos['side'], pos['level'])
            ref = hand / 2.0 if trade.is_short else hand * 2.0
            trade.adjust_stop_loss(ref, stoploss_from_absolute(
                hand, ref, is_short=trade.is_short, leverage=trade.leverage or 1.0))

    def custom_stoploss(self, pair: str, trade: Trade, current_time: datetime, current_rate: float,
                        current_profit: float, after_fill: bool, **kwargs) -> Optional[float]:
        pos = self.famd_position(trade, current_time)
        if pos is None:
            return None
        hand_over = self._hand_over(trade, pos['side'], pos['level'])
        value = stoploss_from_absolute(hand_over, current_rate, is_short=trade.is_short,
                                       leverage=trade.leverage or 1.0)
        return value if value > 0 and math.isfinite(value) else None

    def custom_exit(self, pair: str, trade: Trade, current_time: datetime, current_rate: float,
                    current_profit: float, **kwargs):
        pos = self.famd_position(trade, current_time)
        if pos is None:
            return None
        # Order of the study: the time stop is queued first, then the opposite signal, then the
        # setup D closes; a stop the candle opens through fills at the open.
        if pos['held'] >= core.MAX_HOLD_BARS:
            return core.TIME_STOP
        if pos['held'] >= 1 and pos['signal'] == (1 if trade.is_short else -1):
            return core.OPPOSITE_SIGNAL
        if pos['close']:
            return pos['close']
        if (current_rate >= pos['level']) if trade.is_short else (current_rate <= pos['level']):
            return core.STOP_GAP
        return None


# ---------------------------------------------------------------------- frozen members x setups
# Grid order of the pre-registration (section 2.5); F = fixed stop, D = breakeven + trail.

class GrokBotFamDSwing50F(GrokBotFamD):
    """Member 0 (Pine default): swing BOS / CHoCH, length 50.  Fixed stop."""
    famd_rule, famd_length, famd_confluence, famd_setup = "swing", 50, None, "F"


class GrokBotFamDSwing50D(GrokBotFamD):
    """Member 0: swing BOS / CHoCH, length 50.  Breakeven + trailing stop."""
    famd_rule, famd_length, famd_confluence, famd_setup = "swing", 50, None, "D"


class GrokBotFamDSwing20F(GrokBotFamD):
    """Member 1: swing BOS / CHoCH, length 20.  Fixed stop."""
    famd_rule, famd_length, famd_confluence, famd_setup = "swing", 20, None, "F"


class GrokBotFamDSwing20D(GrokBotFamD):
    """Member 1: swing BOS / CHoCH, length 20.  Breakeven + trailing stop."""
    famd_rule, famd_length, famd_confluence, famd_setup = "swing", 20, None, "D"


class GrokBotFamDInternalF(GrokBotFamD):
    """Member 2: internal BOS / CHoCH (5 bars), confluence filter off.  Fixed stop."""
    famd_rule, famd_length, famd_confluence, famd_setup = "internal", None, False, "F"


class GrokBotFamDInternalD(GrokBotFamD):
    """Member 2: internal BOS / CHoCH, confluence off.  Breakeven + trailing stop."""
    famd_rule, famd_length, famd_confluence, famd_setup = "internal", None, False, "D"


class GrokBotFamDInternalConfF(GrokBotFamD):
    """Member 3: internal BOS / CHoCH, confluence filter on.  Fixed stop."""
    famd_rule, famd_length, famd_confluence, famd_setup = "internal", None, True, "F"


class GrokBotFamDInternalConfD(GrokBotFamD):
    """Member 3: internal BOS / CHoCH, confluence on.  Breakeven + trailing stop."""
    famd_rule, famd_length, famd_confluence, famd_setup = "internal", None, True, "D"


class GrokBotFamDEmaF(GrokBotFamD):
    """Member 4: EMA 21 / 55 cross.  Fixed stop."""
    famd_rule, famd_length, famd_confluence, famd_setup = "ema", None, None, "F"


class GrokBotFamDEmaD(GrokBotFamD):
    """Member 4: EMA 21 / 55 cross.  Breakeven + trailing stop."""
    famd_rule, famd_length, famd_confluence, famd_setup = "ema", None, None, "D"


class GrokBotFamDBbRsiF(GrokBotFamD):
    """Member 5: Bollinger (200, 2.0) + RSI (6) reversal.  Fixed stop."""
    famd_rule, famd_length, famd_confluence, famd_setup = "bbrsi", None, None, "F"


class GrokBotFamDBbRsiD(GrokBotFamD):
    """Member 5: Bollinger + RSI reversal.  Breakeven + trailing stop."""
    famd_rule, famd_length, famd_confluence, famd_setup = "bbrsi", None, None, "D"


class GrokBotFamDFvgF(GrokBotFamD):
    """Member 6: fair value gap on the chart timeframe, auto threshold.  Fixed stop."""
    famd_rule, famd_length, famd_confluence, famd_setup = "fvg", None, None, "F"


class GrokBotFamDFvgD(GrokBotFamD):
    """Member 6: fair value gap, auto threshold.  Breakeven + trailing stop."""
    famd_rule, famd_length, famd_confluence, famd_setup = "fvg", None, None, "D"


FAMD_CLASSES = {
    (0, "F"): "GrokBotFamDSwing50F", (0, "D"): "GrokBotFamDSwing50D",
    (1, "F"): "GrokBotFamDSwing20F", (1, "D"): "GrokBotFamDSwing20D",
    (2, "F"): "GrokBotFamDInternalF", (2, "D"): "GrokBotFamDInternalD",
    (3, "F"): "GrokBotFamDInternalConfF", (3, "D"): "GrokBotFamDInternalConfD",
    (4, "F"): "GrokBotFamDEmaF", (4, "D"): "GrokBotFamDEmaD",
    (5, "F"): "GrokBotFamDBbRsiF", (5, "D"): "GrokBotFamDBbRsiD",
    (6, "F"): "GrokBotFamDFvgF", (6, "D"): "GrokBotFamDFvgD",
}
