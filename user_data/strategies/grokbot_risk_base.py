"""GrokBot risk rules as a Freqtrade strategy base class.

Port of the trading rules in GrokBot's RULES.md / trading/scalping/risk_guard.py:

* 0.5% of equity risked per trade, sized from the stop distance (wider stop -> smaller position).
* ISOLATED margin, leverage capped at 3x.
* Hard stop-loss.  No trailing stop.
* Daily kill-switch: once the UTC day's loss reaches 2.5% of the day's starting equity, no new
  entry until 00:00 UTC.
* 3 consecutive losing trades -> 30 minute cooldown.
* Cash when there is no signal: this class never creates an entry by itself.

Strategies inherit from ``GrokBotRiskBase`` and only provide indicators and signals.
Paper / backtest use only.  Nothing in here needs or reads an API key.

Written against the current upstream strategy interface (INTERFACE_VERSION 3, Freqtrade
2026.11-dev, Python >= 3.12).  The 2022-base version lives on branch grokbot/paper-setup.
"""
import logging
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from freqtrade.exceptions import OperationalException
from freqtrade.exchange import timeframe_to_prev_date
from freqtrade.persistence import Trade
from freqtrade.strategy import IStrategy


logger = logging.getLogger(__name__)

GROK_MAX_LEVERAGE = 3.0           # RULES.md: isolated 3x on every pair
GROK_MAX_RISK_PER_TRADE = 0.005   # RULES.md: 0.5% of equity per trade
GROK_MAX_DAILY_LOSS = 0.025       # RULES.md: 2.5% daily loss stops new risk


def grok_position_stake(equity: float, stop_fraction: float, leverage: float = 1.0,
                        risk_fraction: float = GROK_MAX_RISK_PER_TRADE,
                        cost_fraction: float = 0.0,
                        min_stake: Optional[float] = None,
                        max_stake: Optional[float] = None) -> float:
    """Stake (margin, in stake currency) so that a stop-out loses ``risk_fraction`` of equity.

    risk_amount = risk_fraction * equity
    notional    = risk_amount / (stop_fraction + cost_fraction)
    stake       = notional / leverage

    ``stop_fraction`` is the stop distance as a fraction of the entry PRICE (0.02 = 2%).
    ``cost_fraction`` is the round-trip cost (fees + slippage) as a fraction of notional, so the
    loss at the stop including costs stays inside the risk budget (as GrokBot's RiskGuard does).
    The notional is capped at ``equity * leverage`` and the stake at ``max_stake``.  A stake
    below ``min_stake`` returns 0.0 (skip the trade) - it is never rounded UP, because that
    would risk more than the budget.
    """
    if equity <= 0 or stop_fraction <= 0 or leverage <= 0 or risk_fraction <= 0:
        return 0.0
    risk_amount = equity * risk_fraction
    notional = risk_amount / (stop_fraction + max(0.0, cost_fraction))
    stake = min(notional / leverage, equity)
    if max_stake is not None:
        stake = min(stake, max_stake)
    if stake <= 0 or (min_stake is not None and stake < min_stake):
        return 0.0
    return stake


def grok_daily_loss(day_start_equity: float, realized_today: float,
                    open_unrealized: List[float]) -> float:
    """Loss of the day as a positive number (0.0 when the day is flat or up).

    Realized PnL of trades closed today plus the unrealized LOSS of open trades.  Unrealized
    gains are not counted: open profit must not fund new risk."""
    pnl = realized_today + sum(min(0.0, u) for u in open_unrealized)
    return max(0.0, -pnl)


def grok_kill_switch_hit(day_start_equity: float, realized_today: float,
                         open_unrealized: List[float],
                         limit_fraction: float = GROK_MAX_DAILY_LOSS) -> bool:
    if day_start_equity <= 0:
        return True
    loss = grok_daily_loss(day_start_equity, realized_today, open_unrealized)
    return loss >= day_start_equity * limit_fraction - 1e-9 * max(1.0, day_start_equity)


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


class GrokBotRiskBase(IStrategy):
    """Base class: inherit, set ``timeframe`` / ``stoploss`` and write the three populate_*."""

    INTERFACE_VERSION = 3

    # ---- GrokBot rules (a subclass may tighten them, never loosen: see bot_start) ----
    grok_risk_per_trade = GROK_MAX_RISK_PER_TRADE
    grok_max_daily_loss = GROK_MAX_DAILY_LOSS
    grok_leverage = GROK_MAX_LEVERAGE        # used in futures mode only; spot is always 1x
    grok_roundtrip_cost = 0.001              # 2 x 0.05% taker fee; added to the stop distance
    grok_max_consecutive_losses = 3
    grok_cooldown_minutes = 30

    # ---- hard stop, no trailing ----
    # ``stoploss`` is Freqtrade's ratio on the STAKE: price distance = |stoploss| / leverage.
    # -0.06 at 3x = a hard stop 2% away from the entry price.
    stoploss = -0.06
    trailing_stop = False
    use_custom_stoploss = False
    minimal_roi = {"0": 100.0}               # no ROI exit unless a subclass defines one
    position_adjustment_enable = False       # no averaging down under a per-trade risk cap

    order_types = {
        'entry': 'market',
        'exit': 'market',
        'stoploss': 'market',
        # live: the stop rests on the exchange.  Binance futures takes it as a stop-MARKET
        # order.  Hyperliquid only offers a stop-LIMIT in current Freqtrade: a Hyperliquid
        # config must override 'stoploss' to 'limit' (a gap can then jump over the limit).
        'stoploss_on_exchange': True,
        'stoploss_on_exchange_interval': 60,
    }

    _grok_kill_day: Optional[str] = None
    _grok_validated = False

    @property
    def protections(self):
        # Second layer next to the checks in confirm_trade_entry (live / dry-run always, backtest
        # with --enable-protections): 3 stop-outs within 24h lock every pair for 30 minutes.
        # Freqtrade's MaxDrawdown protection is NOT used for the 2.5% rule: it adds up per-trade
        # profit ratios on the stake, not account equity, so it cannot express "2.5% of equity".
        return [{"method": "StoplossGuard", "lookback_period": 1440, "trade_limit": 3,
                 "stop_duration": 30, "only_per_pair": False}]

    # ------------------------------------------------------------------ validation

    def bot_start(self, **kwargs) -> None:
        self.grok_validate()

    def grok_validate(self) -> None:
        """Refuse to run a configuration that breaks a GrokBot hard rule."""
        cfg = self.config
        errors = []
        if self.trailing_stop or cfg.get('trailing_stop'):
            errors.append("trailing_stop must be False (hard stop only)")
        if self.use_custom_stoploss:
            errors.append("use_custom_stoploss must be False (a custom stop can trail)")
        if not (0 < self.grok_risk_per_trade <= GROK_MAX_RISK_PER_TRADE):
            errors.append("grok_risk_per_trade must be in (0, %s]" % GROK_MAX_RISK_PER_TRADE)
        if not (0 < self.grok_max_daily_loss <= GROK_MAX_DAILY_LOSS):
            errors.append("grok_max_daily_loss must be in (0, %s]" % GROK_MAX_DAILY_LOSS)
        if not (1.0 <= self.grok_leverage <= GROK_MAX_LEVERAGE):
            errors.append("grok_leverage must be in [1, %s]" % GROK_MAX_LEVERAGE)
        if not (-1.0 < self.stoploss < 0):
            errors.append("stoploss must be a real stop in (-1, 0)")
        if self.position_adjustment_enable:
            errors.append("position_adjustment_enable must be False")
        if str(cfg.get('trading_mode', 'spot')).lower().endswith('futures') and \
                not str(cfg.get('margin_mode', '')).lower().endswith('isolated'):
            errors.append("futures needs margin_mode = isolated")
        if cfg.get('force_entry_enable') or cfg.get('forcebuy_enable'):
            errors.append("force_entry_enable must be off (no forced entries)")
        if not cfg.get('dry_run', True):
            errors.append("dry_run must be true (paper only)")
        if (cfg.get('edge') or {}).get('enabled'):
            errors.append("edge must be disabled (it replaces the sizing and the stop)")
        # Current Freqtrade switches stoploss_on_exchange off by itself in backtest / hyperopt
        # (the stop is simulated on the candles), so the rule is checked for dry-run / live.
        runmode = str(getattr(cfg.get('runmode'), 'value', cfg.get('runmode') or '')).lower()
        if runmode not in ('backtest', 'hyperopt') and \
                not self.order_types.get('stoploss_on_exchange'):
            errors.append("order_types.stoploss_on_exchange must be true")
        if not (1 <= self.grok_max_consecutive_losses <= 3):
            errors.append("grok_max_consecutive_losses must be in [1, 3]")
        if self.grok_cooldown_minutes < 30:
            errors.append("grok_cooldown_minutes must be >= 30")
        api = cfg.get('api_server') or {}
        if api.get('enabled') and str(api.get('listen_ip_address', '')) not in (
                '127.0.0.1', 'localhost', '::1'):
            errors.append("api_server.listen_ip_address must be 127.0.0.1 (localhost only)")
        if errors:
            raise OperationalException("GrokBot risk rules: " + "; ".join(errors))
        self._grok_validated = True

    # ------------------------------------------------------------------ leverage

    def grok_is_futures(self) -> bool:
        return str(self.config.get('trading_mode', 'spot')).lower().endswith('futures')

    def grok_effective_leverage(self, max_leverage: float = GROK_MAX_LEVERAGE) -> float:
        if not self.grok_is_futures():
            return 1.0
        return max(1.0, min(float(self.grok_leverage), GROK_MAX_LEVERAGE, float(max_leverage)))

    def leverage(self, pair: str, current_time: datetime, current_rate: float,
                 proposed_leverage: float, max_leverage: float, entry_tag: Optional[str],
                 side: str, **kwargs) -> float:
        return self.grok_effective_leverage(max_leverage)

    # ------------------------------------------------------------------ equity

    def grok_last_rate(self, trade: Trade, current_time: datetime) -> float:
        """Close of the trade's pair's last candle that closed before ``current_time`` (open rate
        when there is no data).  Filtered by time: the backtest dataprovider slices every pair
        with the index of the pair being processed."""
        if self.dp is None:
            return float(trade.open_rate)
        df, _ = self.dp.get_analyzed_dataframe(trade.pair, self.timeframe)
        if df is not None and len(df) > 0:
            start = timeframe_to_prev_date(self.timeframe, _utc(current_time))
            df = df.loc[df['date'] < start]
            if len(df) > 0:
                return float(df['close'].iloc[-1])
        return float(trade.open_rate)

    def grok_realized_equity(self, open_trades: List[Trade]) -> float:
        """Wallet in stake currency with open stakes added back: start capital + closed PnL."""
        free = float(self.wallets.get_free(self.config['stake_currency']))
        return free + sum(float(t.stake_amount) for t in open_trades)

    def grok_day_state(self, current_time: datetime) -> dict:
        now = _utc(current_time)
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        open_trades = Trade.get_trades_proxy(is_open=True)
        # no close_date filter in the query: it is exclusive, and a backtest stamps an exit with
        # its candle's open time, so a 00:00 UTC close would be lost
        closed_today = [t for t in Trade.get_trades_proxy(is_open=False)
                        if t.close_date is not None and day_start <= _utc(t.close_date) <= now]
        realized_today = sum(float(t.close_profit_abs or 0.0) for t in closed_today)
        equity = self.grok_realized_equity(open_trades)
        unrealized = [float(t.calc_profit(self.grok_last_rate(t, now))) for t in open_trades]
        return {"day": day_start.strftime("%Y-%m-%d"), "equity": equity,
                "day_start_equity": equity - realized_today,
                "realized_today": realized_today, "unrealized": unrealized}

    # ------------------------------------------------------------------ gates

    def grok_kill_switch_active(self, current_time: datetime) -> bool:
        """True when the 2.5% daily-loss kill-switch blocks new entries.  Latched until 00:00 UTC."""
        s = self.grok_day_state(current_time)
        if self._grok_kill_day is not None and s["day"] < self._grok_kill_day:
            self._grok_kill_day = None                      # time went back: a new backtest run
        if self._grok_kill_day == s["day"]:
            return True
        if grok_kill_switch_hit(s["day_start_equity"], s["realized_today"], s["unrealized"],
                                self.grok_max_daily_loss):
            self._grok_kill_day = s["day"]
            logger.warning("GrokBot kill-switch: daily loss %.2f reached %.1f%% of day-start equity "
                           "%.2f; no new entries until 00:00 UTC",
                           grok_daily_loss(s["day_start_equity"], s["realized_today"],
                                           s["unrealized"]),
                           100 * self.grok_max_daily_loss, s["day_start_equity"])
            return True
        return False

    def grok_cooldown_active(self, current_time: datetime) -> bool:
        """3 losing trades in a row -> no entry for 30 minutes after the last of them."""
        n = self.grok_max_consecutive_losses
        closed = [t for t in Trade.get_trades_proxy(is_open=False) if t.close_date is not None]
        closed.sort(key=lambda t: _utc(t.close_date))
        last = closed[-n:]
        if len(last) < n or any(float(t.close_profit_abs or 0.0) >= 0 for t in last):
            return False
        return _utc(current_time) < _utc(last[-1].close_date) + timedelta(
            minutes=self.grok_cooldown_minutes)

    def confirm_trade_entry(self, pair: str, order_type: str, amount: float, rate: float,
                            time_in_force: str, current_time: datetime,
                            entry_tag: Optional[str], side: str, **kwargs) -> bool:
        # Fail closed: Freqtrade treats an exception in this callback as "confirmed".
        try:
            if not self._grok_validated:
                self.grok_validate()
            if self.grok_kill_switch_active(current_time):
                return False
            if self.grok_cooldown_active(current_time):
                return False
            return True
        except Exception as e:
            logger.error("GrokBot risk gate failed, entry refused: %s", e)
            return False

    def bot_loop_start(self, current_time: Optional[datetime] = None, **kwargs) -> None:
        # live / dry-run: evaluate every loop so the switch latches even without a signal
        try:
            self.grok_kill_switch_active(current_time or datetime.now(timezone.utc))
        except Exception as e:                              # never break the bot loop
            logger.warning("GrokBot kill-switch check failed: %s", e)

    # ------------------------------------------------------------------ sizing

    def grok_stop_fraction(self, pair: str, current_rate: float, side: str,
                           leverage: float) -> float:
        """Stop distance as a fraction of the entry price.  Default: the hard ``stoploss``."""
        return abs(self.stoploss) / leverage

    def custom_stake_amount(self, pair: str, current_time: datetime, current_rate: float,
                            proposed_stake: float, min_stake: Optional[float], max_stake: float,
                            leverage: float, entry_tag: Optional[str], side: str,
                            **kwargs) -> float:
        # Fail closed: Freqtrade falls back to the proposed (unlimited) stake on an exception.
        try:
            if not self._grok_validated:
                self.grok_validate()
            if self.grok_kill_switch_active(current_time):
                return 0.0
            # ``leverage`` is what Freqtrade will really use (our leverage() callback, possibly
            # reduced by the exchange); never size for more than the 3x cap
            lev = self.grok_effective_leverage(max(1.0, float(leverage or 1.0)))
            equity = self.grok_realized_equity(Trade.get_trades_proxy(is_open=True))
            return grok_position_stake(
                equity=equity,
                stop_fraction=self.grok_stop_fraction(pair, current_rate, side, lev),
                leverage=lev,
                risk_fraction=self.grok_risk_per_trade,
                cost_fraction=self.grok_roundtrip_cost,
                min_stake=min_stake, max_stake=max_stake)
        except Exception as e:
            logger.error("GrokBot sizing failed, no entry: %s", e)
            return 0.0
