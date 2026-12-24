"""Tests of the GrokBot risk base (user_data/strategies/grokbot_risk_base.py) and of the
no-look-ahead property of the ported BB + ATR DCA signals."""
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from freqtrade.exceptions import OperationalException


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'user_data' / 'strategies'))

import grokbot_risk_base as rb  # noqa: E402
import grokbot_sbd_core as sbd_core  # noqa: E402
from grokbot_sbd import GrokBotSbdRisk  # noqa: E402


NOW = datetime(2026, 6, 15, 12, 0, tzinfo=timezone.utc)
DAY = datetime(2026, 6, 15, 0, 0, tzinfo=timezone.utc)


class FakeTrade:
    def __init__(self, pair='BTC/USDT', stake=0.0, profit=0.0, close_date=None, unrealized=0.0):
        self.pair, self.stake_amount, self.open_rate = pair, stake, 100.0
        self.close_profit_abs, self.close_date, self._unrealized = profit, close_date, unrealized

    def calc_profit(self, rate=None):
        return self._unrealized


def make_strategy(mocker, mode='futures', free=10000.0, open_trades=(), closed_trades=(),
                  **config):
    conf = {'stake_currency': 'USDT', 'trading_mode': mode, 'margin_mode': 'isolated',
            'dry_run': True}
    conf.update(config)
    strategy = GrokBotSbdRisk(conf)
    strategy.wallets = MagicMock()
    strategy.wallets.get_free.return_value = free
    strategy.dp = None
    book = {'open': list(open_trades), 'closed': list(closed_trades)}

    def proxy(*, pair=None, is_open=None, open_date=None, close_date=None):
        assert close_date is None, "the exclusive close_date filter loses 00:00 UTC closes"
        return list(book['open'] if is_open else book['closed'])

    mocker.patch.object(rb.Trade, 'get_trades_proxy', side_effect=proxy)
    return strategy, book


def stake(strategy, when=NOW, min_stake=10.0, max_stake=1e9, lev=None):
    if lev is None:        # what Freqtrade passes: the result of the leverage() callback
        lev = strategy.leverage('BTC/USDT', when, 100.0, 1.0, 125.0, None, 'long')
    return strategy.custom_stake_amount(
        pair='BTC/USDT', current_time=when, current_rate=100.0, proposed_stake=3000.0,
        min_stake=min_stake, max_stake=max_stake, leverage=lev, entry_tag=None, side='long')


def confirm(strategy, when=NOW):
    return strategy.confirm_trade_entry(
        pair='BTC/USDT', order_type='market', amount=1.0, rate=100.0, time_in_force='gtc',
        current_time=when, entry_tag=None, side='long')


# ---------------------------------------------------------------- sizing (pure)

def test_stake_risks_half_percent_of_equity_at_the_stop():
    s = rb.grok_position_stake(equity=10000, stop_fraction=0.02, leverage=3)
    assert s == pytest.approx(50 / 0.02 / 3)
    assert s * 3 * 0.02 == pytest.approx(0.005 * 10000)      # loss at the stop = 50 USDT


def test_wider_stop_means_smaller_position():
    tight = rb.grok_position_stake(10000, 0.01, 3)
    wide = rb.grok_position_stake(10000, 0.04, 3)
    assert wide == pytest.approx(tight / 4)
    assert tight * 3 * 0.01 == pytest.approx(wide * 3 * 0.04)


def test_costs_stay_inside_the_risk_budget():
    s = rb.grok_position_stake(10000, 0.02, 3, cost_fraction=0.001)
    assert s * 3 * (0.02 + 0.001) == pytest.approx(50)
    assert s < rb.grok_position_stake(10000, 0.02, 3)


def test_leverage_does_not_change_the_money_at_risk():
    for lev in (1, 2, 3):
        s = rb.grok_position_stake(10000, 0.02, lev)
        assert s * lev * 0.02 == pytest.approx(50)


def test_stake_below_minimum_skips_the_trade_instead_of_rounding_up():
    assert rb.grok_position_stake(1000, 0.05, 3, min_stake=50) == 0.0
    assert rb.grok_position_stake(1000, 0.05, 3, min_stake=30) == pytest.approx(5 / 0.05 / 3)


def test_stake_capped_by_max_stake_and_by_equity():
    assert rb.grok_position_stake(10000, 0.02, 3, max_stake=500) == 500
    assert rb.grok_position_stake(10000, 0.001, 1) == 10000          # notional <= equity * lev


@pytest.mark.parametrize('equity,stop,lev', [(0, 0.02, 3), (-5, 0.02, 3), (10000, 0, 3),
                                             (10000, 0.02, 0)])
def test_stake_zero_on_bad_input(equity, stop, lev):
    assert rb.grok_position_stake(equity, stop, lev) == 0.0


# ---------------------------------------------------------------- sizing (strategy)

def test_custom_stake_amount_futures(mocker):
    # stoploss -0.06 on the stake at 3x = 2% of price; + 0.1% round-trip cost
    strategy, _ = make_strategy(mocker, free=9000.0, open_trades=[FakeTrade(stake=1000.0)])
    assert stake(strategy) == pytest.approx(0.005 * 10000 / (0.02 + 0.001) / 3)


def test_custom_stake_amount_spot_uses_no_leverage(mocker):
    strategy, _ = make_strategy(mocker, mode='spot')
    assert stake(strategy) == pytest.approx(0.005 * 10000 / (0.06 + 0.001))


def test_custom_stake_amount_respects_min_and_max(mocker):
    strategy, _ = make_strategy(mocker)
    assert stake(strategy, max_stake=200.0) == 200.0
    assert stake(strategy, min_stake=5000.0) == 0.0


# ---------------------------------------------------------------- leverage cap

def test_stake_follows_the_leverage_freqtrade_passes_but_never_above_3x(mocker):
    # current Freqtrade hands the effective leverage to custom_stake_amount
    strategy, _ = make_strategy(mocker)
    at3 = stake(strategy, lev=3.0)
    assert stake(strategy, lev=50.0) == pytest.approx(at3)            # sized as 3x at most
    at2 = stake(strategy, lev=2.0)                                    # exchange allowed only 2x
    # stoploss is on the stake: at 2x the stop is 3% from the entry price, the notional shrinks
    assert at2 * 2.0 * (0.06 / 2.0 + 0.001) == pytest.approx(0.005 * 10000)
    assert at3 * 3.0 * (0.06 / 3.0 + 0.001) == pytest.approx(0.005 * 10000)


def test_leverage_capped_at_3x(mocker):
    strategy, _ = make_strategy(mocker)
    lev = strategy.leverage('BTC/USDT', NOW, 100.0, proposed_leverage=10.0, max_leverage=125.0,
                            entry_tag=None, side='long')
    assert lev == 3.0
    assert strategy.leverage('BTC/USDT', NOW, 100.0, 10.0, 2.0, None, 'long') == 2.0


def test_leverage_is_1x_in_spot(mocker):
    strategy, _ = make_strategy(mocker, mode='spot')
    assert strategy.leverage('BTC/USDT', NOW, 100.0, 10.0, 125.0, None, 'long') == 1.0


def test_leverage_above_3x_is_refused_and_never_returned(mocker):
    strategy, _ = make_strategy(mocker)
    strategy.grok_leverage = 5.0
    assert strategy.leverage('BTC/USDT', NOW, 100.0, 10.0, 125.0, None, 'long') == 3.0
    with pytest.raises(OperationalException, match='grok_leverage'):
        strategy.bot_start()


# ---------------------------------------------------------------- hard rules

def test_default_rules_validate(mocker):
    strategy, _ = make_strategy(mocker)
    strategy.bot_start()
    assert strategy.trailing_stop is False
    assert strategy.use_custom_stoploss is False
    assert strategy.position_adjustment_enable is False


@pytest.mark.parametrize('attr,value,match', [
    ('trailing_stop', True, 'trailing_stop'),
    ('use_custom_stoploss', True, 'use_custom_stoploss'),
    ('grok_risk_per_trade', 0.01, 'grok_risk_per_trade'),
    ('grok_max_daily_loss', 0.05, 'grok_max_daily_loss'),
    ('stoploss', -1.0, 'stoploss'),
    ('position_adjustment_enable', True, 'position_adjustment_enable'),
    ('grok_cooldown_minutes', 0, 'grok_cooldown_minutes'),
    ('grok_max_consecutive_losses', 99, 'grok_max_consecutive_losses'),
    ('order_types', {'entry': 'market', 'exit': 'market', 'stoploss': 'market',
                     'stoploss_on_exchange': False}, 'stoploss_on_exchange'),
])
def test_loosened_rule_is_refused(mocker, attr, value, match):
    strategy, _ = make_strategy(mocker)
    setattr(strategy, attr, value)
    with pytest.raises(OperationalException, match=match):
        strategy.bot_start()


@pytest.mark.parametrize('config,match', [
    ({'margin_mode': 'cross'}, 'isolated'),
    ({'force_entry_enable': True}, 'force_entry_enable'),
    ({'trailing_stop': True}, 'trailing_stop'),
    ({'dry_run': False}, 'dry_run'),
    ({'edge': {'enabled': True}}, 'edge'),
    ({'api_server': {'enabled': True, 'listen_ip_address': '0.0.0.0'}}, 'api_server'),
])
def test_bad_config_is_refused(mocker, config, match):
    strategy, _ = make_strategy(mocker, **config)
    with pytest.raises(OperationalException, match=match):
        strategy.bot_start()


def test_stoploss_on_exchange_is_required_outside_backtest(mocker):
    from freqtrade.enums import RunMode
    for mode in (RunMode.DRY_RUN, RunMode.LIVE, None):
        strategy, _ = make_strategy(mocker, runmode=mode)
        strategy.order_types = dict(strategy.order_types, stoploss_on_exchange=False)
        with pytest.raises(OperationalException, match='stoploss_on_exchange'):
            strategy.bot_start()
    # backtesting itself turns the flag off before bot_start: that must not block a backtest
    strategy, _ = make_strategy(mocker, runmode=RunMode.BACKTEST)
    strategy.order_types = dict(strategy.order_types, stoploss_on_exchange=False)
    strategy.bot_start()


def test_api_server_on_localhost_is_accepted(mocker):
    strategy, _ = make_strategy(
        mocker, api_server={'enabled': True, 'listen_ip_address': '127.0.0.1'})
    strategy.bot_start()


def test_paper_config_file_is_safe():
    import json
    root = Path(__file__).resolve().parents[2]
    cfg = json.loads((root / 'user_data' / 'config.grokbot.json').read_text())
    assert cfg['dry_run'] is True
    assert cfg['exchange']['key'] == '' and cfg['exchange']['secret'] == ''
    assert cfg['force_entry_enable'] is False
    api = cfg['api_server']
    assert api['enabled'] is True and api['listen_ip_address'] == '127.0.0.1'
    # the login lives in the gitignored secrets file, never in the committed config
    assert not ({'password', 'jwt_secret_key', 'ws_token', 'username'} & set(api))
    assert cfg['add_config_files'] == ['config.grokbot.secrets.json']


def test_gates_fail_closed_when_the_check_itself_breaks(mocker):
    # Freqtrade's wrapper would turn an exception into "confirmed" / the proposed stake
    strategy, _ = make_strategy(mocker)
    strategy.wallets.get_free.side_effect = RuntimeError("wallet down")
    assert confirm(strategy) is False
    assert stake(strategy) == 0.0


def test_gates_refuse_entries_of_an_invalid_setup_even_without_bot_start(mocker):
    strategy, _ = make_strategy(mocker, dry_run=False)
    assert confirm(strategy) is False
    assert stake(strategy) == 0.0


# ---------------------------------------------------------------- daily kill-switch (pure)

def test_kill_switch_threshold_is_2_5_percent_of_day_start_equity():
    assert rb.grok_kill_switch_hit(10000, -250.0, []) is True
    assert rb.grok_kill_switch_hit(10000, -249.99, []) is False
    assert rb.grok_kill_switch_hit(20000, -250.0, []) is False


def test_kill_switch_counts_realized_plus_unrealized_loss():
    assert rb.grok_kill_switch_hit(10000, -150.0, [-60.0, -40.0]) is True
    assert rb.grok_kill_switch_hit(10000, 0.0, [-250.0]) is True
    assert rb.grok_kill_switch_hit(10000, -150.0, [-60.0]) is False


def test_open_profit_does_not_offset_the_days_loss():
    assert rb.grok_kill_switch_hit(10000, -250.0, [+900.0]) is True
    assert rb.grok_daily_loss(10000, -100.0, [+900.0, -20.0]) == pytest.approx(120.0)
    assert rb.grok_daily_loss(10000, +300.0, [-20.0]) == 0.0


# ---------------------------------------------------------------- daily kill-switch (strategy)

def test_kill_switch_blocks_entries_and_sizes_to_zero(mocker):
    # wallet 9740 = 10000 at day start - 260 lost today
    lost = FakeTrade(profit=-260.0, close_date=NOW - timedelta(hours=2))
    strategy, _ = make_strategy(mocker, free=9740.0, closed_trades=[lost])
    assert strategy.grok_day_state(NOW)['day_start_equity'] == pytest.approx(10000.0)
    assert confirm(strategy) is False
    assert stake(strategy) == 0.0


def test_no_kill_switch_below_the_limit(mocker):
    lost = FakeTrade(profit=-240.0, close_date=NOW - timedelta(hours=2))
    strategy, _ = make_strategy(mocker, free=9760.0, closed_trades=[lost])
    assert confirm(strategy) is True
    assert stake(strategy) > 0


def test_kill_switch_uses_unrealized_loss_of_open_trades(mocker):
    lost = FakeTrade(profit=-150.0, close_date=NOW - timedelta(hours=2))
    bag = FakeTrade(stake=1000.0, unrealized=-110.0)
    strategy, _ = make_strategy(mocker, free=8850.0, open_trades=[bag], closed_trades=[lost])
    assert confirm(strategy) is False


def test_yesterdays_loss_does_not_count_today(mocker):
    old = FakeTrade(profit=-400.0, close_date=DAY - timedelta(minutes=1))
    strategy, _ = make_strategy(mocker, free=9600.0, closed_trades=[old])
    assert strategy.grok_day_state(NOW)['realized_today'] == 0.0
    assert confirm(strategy) is True


def test_loss_closed_exactly_at_midnight_counts_today(mocker):
    # a backtest stamps an exit with its candle's open time, 00:00 UTC included
    lost = FakeTrade(profit=-260.0, close_date=DAY)
    strategy, _ = make_strategy(mocker, free=9740.0, closed_trades=[lost])
    assert confirm(strategy) is False


def test_naive_close_dates_are_read_as_utc(mocker):
    lost = FakeTrade(profit=-260.0, close_date=(NOW - timedelta(hours=1)).replace(tzinfo=None))
    strategy, _ = make_strategy(mocker, free=9740.0, closed_trades=[lost])
    assert confirm(strategy) is False


def test_kill_switch_latches_until_midnight_utc_then_resets(mocker):
    bag = FakeTrade(stake=1000.0, unrealized=-300.0)
    strategy, book = make_strategy(mocker, free=9000.0, open_trades=[bag])
    assert confirm(strategy) is False
    bag._unrealized = +50.0                      # price recovers the same day: still blocked
    assert confirm(strategy, NOW + timedelta(hours=3)) is False
    assert confirm(strategy, DAY + timedelta(days=1, minutes=1)) is True


def test_latch_is_dropped_when_time_goes_back(mocker):
    bag = FakeTrade(stake=1000.0, unrealized=-300.0)
    strategy, book = make_strategy(mocker, free=9000.0, open_trades=[bag])
    assert confirm(strategy) is False
    book['open'] = []                            # a new backtest run starts earlier, flat
    strategy.wallets.get_free.return_value = 10000.0
    assert confirm(strategy, DAY - timedelta(days=30)) is True


# ---------------------------------------------------------------- loss cooldown

def _losses(n, last_close, profit=-10.0):
    return [FakeTrade(profit=profit, close_date=last_close - timedelta(hours=n - 1 - i))
            for i in range(n)]


def test_three_losses_in_a_row_start_a_30_minute_cooldown(mocker):
    strategy, _ = make_strategy(mocker, closed_trades=_losses(3, NOW - timedelta(minutes=10)))
    assert confirm(strategy) is False
    assert confirm(strategy, NOW + timedelta(minutes=21)) is True


def test_no_cooldown_after_two_losses_or_a_win_in_between(mocker):
    strategy, book = make_strategy(mocker, closed_trades=_losses(2, NOW - timedelta(minutes=10)))
    assert confirm(strategy) is True
    trades = _losses(3, NOW - timedelta(minutes=10))
    trades[1].close_profit_abs = 5.0
    book['closed'] = trades
    assert confirm(strategy) is True


# ---------------------------------------------------------------- no look-ahead in the signals

def _random_bars(n, seed):
    rnd, px, o, h, l, c = random.Random(seed), 100.0, [], [], [], []
    for _ in range(n):
        op = px
        cl = op * (1.0 + rnd.gauss(0.0, 0.02))
        o.append(op)
        c.append(cl)
        h.append(max(op, cl) * (1.0 + abs(rnd.gauss(0.0, 0.005))))
        l.append(min(op, cl) * (1.0 - abs(rnd.gauss(0.0, 0.005))))
        px = cl
    return o, h, l, c


@pytest.mark.parametrize('detector', sbd_core.DETECTORS)
def test_signals_do_not_change_when_future_bars_are_added(detector):
    o, h, l, c = _random_bars(700, seed=7)
    atr, entry, exit_ = sbd_core.signals(o, h, l, c, detector)
    assert sum(entry) > 0 and sum(exit_) > 0
    for cut in (120, 333, 500, 699):
        a2, e2, x2 = sbd_core.signals(o[:cut], h[:cut], l[:cut], c[:cut], detector)
        assert e2 == entry[:cut]
        assert x2 == exit_[:cut]
        assert a2 == atr[:cut]
