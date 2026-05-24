"""Broker abstraction.

The orchestrator depends only on this interface, so a different venue
(another broker, or a future crypto exchange module) can be dropped in without
touching the loop or the strategy. Crypto is intentionally out of scope for now.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from tinywarren.models import ExecutionReport, PortfolioState, TradeInstruction


class ExecutionClient(ABC):
    @abstractmethod
    def get_portfolio_state(self) -> PortfolioState:
        """Cash, equity, buying power, and open positions."""

    @abstractmethod
    def execute(self, trades: list[TradeInstruction]) -> ExecutionReport:
        """Submit orders and return a per-order report."""
