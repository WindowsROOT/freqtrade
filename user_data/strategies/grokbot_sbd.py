"""GrokBot "simple BB + ATR DCA" (PR #23, verdict NO-GO) as Freqtrade strategies.

Two families live here:

* ``GrokBotSbdParity`` and its two frozen subclasses reproduce the study as it was run:
  SPOT, long only, no leverage, DCA ladder through ``adjust_trade_position``, risk variant
  "noloss" (never sell at a loss) or "nostop".  They deliberately do NOT use GrokBot's risk
  rules - the study's "never sell at a loss" variant has no stop at all, which is the opposite
  of a hard stop with 0.5% risk.  They exist to check that Freqtrade reproduces the numbers.
  Do not paper trade them: PR #23 concluded NO-GO.

* ``GrokBotSbdRisk`` uses the same entry / exit signals under ``GrokBotRiskBase``: one entry
  (no DCA), hard stop, 0.5% risk sizing, 3x cap, daily kill-switch.  It is the wiring example
  for the futures paper config, not a strategy with a proven edge.

Fill model of the study: signals on closed candles, fills at the next candle's open, 0.10% fee
+ 0.05% slippage per side.  Freqtrade has no slippage setting, so the parity config charges
fee = 0.15% and this file adds the slippage back where the study compares against a fill price.
"""
import json
import os
from datetime import datetime, timezone
from typing import Optional

from pandas import DataFrame

from freqtrade.exchange import timeframe_to_prev_date, timeframe_to_seconds
from freqtrade.persistence import Trade
from freqtrade.strategy import IStrategy

from grokbot_risk_base import GrokBotRiskBase
from grokbot_sbd_core import add_signals


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


class GrokBotSbdParity(IStrategy):
    """SPOT parity port.  Subclasses freeze (detector, risk, max buys, ATR step, timeframe)."""

    INTERFACE_VERSION = 3
    can_short = False

    # ---- study parameters (overridden by the frozen subclasses) ----
    sbd_detector = "pivot"        # 'bb' | 'donchian' | 'pivot'
    sbd_risk = "noloss"           # 'noloss' (sell only in profit) | 'nostop' (sell on any signal)
    sbd_max_buys = 5              # N
    sbd_atr_step = 2.0            # k: add every k x ATR below the last buy
    sbd_slippage = 0.0005         # per side; charged through the config fee (0.0010 + 0.0005)

    timeframe = '4h'
    startup_candle_count = 400    # ATR warm-up + 200-bar pivot memory
    process_only_new_candles = True

    # The study has no stop and no ROI target: exits are signals only.
    stoploss = -0.99
    trailing_stop = False
    use_custom_stoploss = False
    minimal_roi = {"0": 100.0}
    use_exit_signal = True
    exit_profit_only = False

    position_adjustment_enable = True
    max_entry_position_adjustment = -1     # the ladder is limited by sbd_max_buys below

    order_types = {'entry': 'market', 'exit': 'market', 'stoploss': 'market',
                   'stoploss_on_exchange': False}

    # ------------------------------------------------------------------ signals

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        return add_signals(dataframe, self.sbd_detector)

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[dataframe['sbd_entry'] == 1, 'enter_long'] = 1
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        # Exits go through custom_exit(): the study lets an entry signal win over an exit
        # signal when flat, while Freqtrade drops an entry whose candle also carries exit_long.
        dataframe['exit_long'] = 0
        return dataframe

    # ------------------------------------------------------------------ helpers

    def _fee(self) -> float:
        fee = self.config.get('fee')
        return float(fee) if fee is not None else 0.0010 + self.sbd_slippage

    def _signal_candle(self, pair: str, current_time: datetime):
        """The candle that closed right before the candle ``current_time`` is in, or None."""
        df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if df is None or len(df) == 0:
            return None
        now = _utc(current_time)
        start = timeframe_to_prev_date(self.timeframe, now)
        df = df.loc[df['date'] < start]
        if len(df) == 0:
            return None
        last = df.iloc[-1]
        age = (start - _utc(last['date'].to_pydatetime())).total_seconds()
        if age != timeframe_to_seconds(self.timeframe):
            return None                       # stale data: no decision
        return last

    def sbd_decision(self, trade: Trade, current_time: datetime) -> Optional[str]:
        """What the study queues at the close of the last candle: 'sell', 'buy' or None.

        'sell': exit signal (and, for noloss, the position is in profit at that close after
        costs).  Otherwise 'buy' when fewer than N buys are filled and the close is at least
        k x ATR below the last buy.  Nothing is decided in a candle that already had a fill."""
        last = self._signal_candle(trade.pair, current_time)
        if last is None:
            return None
        start = timeframe_to_prev_date(self.timeframe, _utc(current_time))
        buys = trade.select_filled_orders(trade.entry_side)
        if not buys:
            return None
        if any(o.order_filled_date is not None and _utc(o.order_filled_date) >= start
               for o in buys):
            return None
        close = float(last['close'])
        if last['sbd_exit'] == 1 and (
                self.sbd_risk != "noloss"
                or trade.calc_close_trade_value(close) > trade.open_trade_value):
            return 'sell'
        atr = float(last['sbd_atr'])
        last_fill = float(buys[-1].safe_price) * (1.0 + self.sbd_slippage)
        if len(buys) < self.sbd_max_buys and atr == atr and \
                close <= last_fill - self.sbd_atr_step * atr:
            return 'buy'
        return None

    # ------------------------------------------------------------------ callbacks

    def custom_stake_amount(self, pair: str, current_time: datetime, current_rate: float,
                            proposed_stake: float, min_stake: Optional[float], max_stake: float,
                            leverage: float, entry_tag: Optional[str], side: str,
                            **kwargs) -> float:
        # Tranche = cash / N at the first buy.  Freqtrade charges the fee on top of the stake.
        cash = float(self.wallets.get_free(self.config['stake_currency']))
        return cash / self.sbd_max_buys / (1.0 + self._fee())

    def adjust_trade_position(self, trade: Trade, current_time: datetime,
                              current_rate: float, current_profit: float,
                              min_stake: Optional[float], max_stake: float,
                              current_entry_rate: float, current_exit_rate: float,
                              current_entry_profit: float, current_exit_profit: float,
                              **kwargs) -> Optional[float]:
        if self.sbd_decision(trade, current_time) != 'buy':
            return None
        first = trade.select_filled_orders(trade.entry_side)[0]
        tranche = float(first.safe_filled) * float(first.safe_price)
        return min(tranche, max_stake)

    # ------------------------------------------------------------------ fill log (diagnostic)

    _sbd_fill_seen = None

    def sbd_log_fills(self, trade: Trade) -> None:
        """Opt-in, read-only: with GROKBOT_FILL_LOG=<path> every filled entry order is appended
        to that file as one JSON line.  scripts/grokbot/parity_verdict.py rebuilds the
        mark-to-market equity curve from it (same source on the 2022 base and on this base).
        It takes no part in any trading decision."""
        path = os.environ.get('GROKBOT_FILL_LOG')
        if not path:
            return
        if self._sbd_fill_seen is None:
            self._sbd_fill_seen = set()
            open(path, 'w').close()
        for idx, o in enumerate(trade.select_filled_orders(trade.entry_side)):
            if o.order_filled_date is None:
                continue
            key = (trade.pair, int(_utc(trade.open_date).timestamp()), idx)
            if key in self._sbd_fill_seen:
                continue
            self._sbd_fill_seen.add(key)
            with open(path, 'a') as f:
                f.write(json.dumps({
                    "pair": trade.pair, "trade_open_ts": key[1] * 1000, "idx": idx,
                    "filled_ts": int(_utc(o.order_filled_date).timestamp()) * 1000,
                    "price": float(o.safe_price), "amount": float(o.safe_filled)}) + "\n")

    def custom_exit(self, pair: str, trade: Trade, current_time: datetime, current_rate: float,
                    current_profit: float, **kwargs):
        self.sbd_log_fills(trade)
        if self.sbd_decision(trade, current_time) != 'sell':
            return None
        # noloss: the actual fill must be profitable too, otherwise the bag is kept
        if self.sbd_risk == "noloss" and \
                trade.calc_close_trade_value(current_rate) <= trade.open_trade_value:
            return None
        return 'sbd_signal'


class GrokBotSbdEth4h(GrokBotSbdParity):
    """Frozen PR #23 selection for ETHUSDT 4h: pivot / noloss / N5 / k2."""
    timeframe = '4h'
    sbd_detector, sbd_risk, sbd_max_buys, sbd_atr_step = "pivot", "noloss", 5, 2.0


class GrokBotSbdEth1d(GrokBotSbdParity):
    """Frozen PR #23 selection for ETHUSDT 1d: bb / noloss / N5 / k2."""
    timeframe = '1d'
    sbd_detector, sbd_risk, sbd_max_buys, sbd_atr_step = "bb", "noloss", 5, 2.0


class GrokBotSbdRisk(GrokBotRiskBase):
    """Same signals under GrokBot's risk rules: one entry, hard stop, 0.5% risk, 3x cap.

    Long only (the study is long only).  ``stoploss = -0.06`` is on the stake: at 3x the hard
    stop sits 2% below the entry price, in spot (1x) 6% below.  Position size follows from it.
    """
    can_short = False
    timeframe = '4h'
    startup_candle_count = 400
    process_only_new_candles = True
    sbd_detector = "pivot"

    stoploss = -0.06
    use_exit_signal = True
    exit_profit_only = False

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        return add_signals(dataframe, self.sbd_detector)

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[dataframe['sbd_entry'] == 1, 'enter_long'] = 1
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe.loc[(dataframe['sbd_exit'] == 1) & (dataframe['sbd_entry'] == 0),
                      'exit_long'] = 1
        return dataframe
