"""Shared test builders."""

from __future__ import annotations

from tinywarren.config import StrategyConfig
from tinywarren.models import (
    Bar,
    MarketSnapshot,
    Position,
    PortfolioState,
    RefinedPlan,
    Signal,
    SymbolSnapshot,
)
from tinywarren.models import utcnow


def make_snapshot(prices: dict[str, float]) -> MarketSnapshot:
    snap = MarketSnapshot()
    for sym, px in prices.items():
        ss = SymbolSnapshot(symbol=sym, bars=[Bar(
            symbol=sym, timestamp=utcnow(), open=px, high=px, low=px, close=px, volume=1_000_000,
        )])
        ss.last_price = px
        snap.symbols[sym] = ss
    return snap


def make_portfolio(cash: float, equity: float, positions=None) -> PortfolioState:
    return PortfolioState(
        cash=cash,
        equity=equity,
        buying_power=cash * 2,
        positions=positions or {},
    )


def make_position(symbol: str, qty: float, price: float, plpc: float = 0.0) -> Position:
    mv = qty * price
    return Position(
        symbol=symbol,
        qty=qty,
        avg_entry_price=price / (1 + plpc) if plpc != -1 else price,
        current_price=price,
        market_value=mv,
        unrealized_pl=mv * plpc,
        unrealized_plpc=plpc,
    )


def make_plan(signals: dict[str, float], max_gross: float = 0.6, direction: str = "long") -> RefinedPlan:
    return RefinedPlan(
        max_gross_exposure=max_gross,
        signals=[Signal(symbol=s, direction=direction, conviction=c) for s, c in signals.items()],
    )
