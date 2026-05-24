from tinywarren.config import StrategyConfig
from tinywarren.models import OrderSide
from tinywarren.strategy import StrategyEngine

from conftest import make_plan, make_portfolio, make_position, make_snapshot

WATCHLIST = ["AAPL", "MSFT", "NVDA"]


def engine(**overrides) -> StrategyEngine:
    cfg = StrategyConfig(**overrides)
    return StrategyEngine(cfg, WATCHLIST)


def test_single_long_buy_whole_shares():
    eng = engine()
    market = make_snapshot({"AAPL": 100.0})
    pf = make_portfolio(cash=10_000, equity=10_000)
    plan = make_plan({"AAPL": 1.0})

    trades = eng.generate_trades(market, pf, plan)

    assert len(trades) == 1
    t = trades[0]
    assert t.symbol == "AAPL"
    assert t.side == OrderSide.BUY
    # cap at max_position_weight 0.20 -> $2000 / $100 = 20 shares
    assert t.qty == 20


def test_position_weight_cap_enforced():
    # One name, full conviction, gross 0.6 -> still capped at 0.20.
    eng = engine()
    market = make_snapshot({"AAPL": 50.0})
    pf = make_portfolio(cash=10_000, equity=10_000)
    plan = make_plan({"AAPL": 1.0}, max_gross=0.6)

    trades = eng.generate_trades(market, pf, plan)
    # 0.20 * 10000 = 2000 / 50 = 40 shares
    assert trades[0].qty == 40


def test_gross_exposure_split_across_names():
    eng = engine()
    market = make_snapshot({"AAPL": 100.0, "MSFT": 100.0, "NVDA": 100.0})
    pf = make_portfolio(cash=10_000, equity=10_000)
    plan = make_plan({"AAPL": 1.0, "MSFT": 1.0, "NVDA": 1.0}, max_gross=0.6)

    trades = eng.generate_trades(market, pf, plan)
    # each gets 0.20 -> 20 shares; total deployed 60% of equity
    qtys = {t.symbol: t.qty for t in trades}
    assert qtys == {"AAPL": 20, "MSFT": 20, "NVDA": 20}


def test_stop_loss_forces_full_exit():
    eng = engine(stop_loss_pct=0.08)
    market = make_snapshot({"AAPL": 90.0})
    pos = make_position("AAPL", qty=10, price=90.0, plpc=-0.10)  # down 10%
    pf = make_portfolio(cash=5_000, equity=5_900, positions={"AAPL": pos})
    plan = make_plan({"AAPL": 1.0})  # plan still likes it, but stop-loss wins

    trades = eng.generate_trades(market, pf, plan)
    sells = [t for t in trades if t.side == OrderSide.SELL]
    assert any(t.symbol == "AAPL" and t.qty == 10 for t in sells)
    # no buy for AAPL after stop-loss exit
    assert not any(t.symbol == "AAPL" and t.side == OrderSide.BUY for t in trades)


def test_rebalance_threshold_skips_tiny_diff():
    eng = engine(rebalance_threshold=0.05)
    market = make_snapshot({"AAPL": 100.0})
    # already holding ~19% target ~20% -> 1% diff < 5% threshold
    pos = make_position("AAPL", qty=19, price=100.0)
    pf = make_portfolio(cash=8_100, equity=10_000, positions={"AAPL": pos})
    plan = make_plan({"AAPL": 1.0})

    trades = eng.generate_trades(market, pf, plan)
    assert trades == []


def test_min_trade_notional_skips_small_orders():
    eng = engine(min_trade_notional=500.0, rebalance_threshold=0.01)
    market = make_snapshot({"AAPL": 100.0})
    pos = make_position("AAPL", qty=18, price=100.0)  # 18% held, target 20%
    pf = make_portfolio(cash=8_200, equity=10_000, positions={"AAPL": pos})
    plan = make_plan({"AAPL": 1.0})

    trades = eng.generate_trades(market, pf, plan)
    # diff is $200 < $500 min notional -> skipped
    assert trades == []


def test_long_only_ignores_non_long_signals():
    eng = engine(long_only=True)
    market = make_snapshot({"AAPL": 100.0})
    pf = make_portfolio(cash=10_000, equity=10_000)
    plan = make_plan({"AAPL": 1.0}, direction="flat")

    trades = eng.generate_trades(market, pf, plan)
    assert trades == []


def test_buy_capped_by_deployable_cash():
    eng = engine(cash_reserve_pct=0.5, max_position_weight=1.0)
    market = make_snapshot({"AAPL": 100.0})
    pf = make_portfolio(cash=1_000, equity=1_000)  # only $500 deployable after reserve
    plan = make_plan({"AAPL": 1.0}, max_gross=1.0)

    trades = eng.generate_trades(market, pf, plan)
    # deployable cash = 1000 - 0.5*1000 = 500 -> 5 shares max
    assert trades[0].qty == 5


def test_symbols_outside_watchlist_ignored():
    eng = engine()
    market = make_snapshot({"TSLA": 100.0})
    pf = make_portfolio(cash=10_000, equity=10_000)
    plan = make_plan({"TSLA": 1.0})  # not in watchlist
    assert eng.generate_trades(market, pf, plan) == []
