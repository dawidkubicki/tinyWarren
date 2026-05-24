"""Component 5: execution via Alpaca Trading API (US equities only).

Safety posture:
  * ``config.dry_run`` -> orders are logged as SKIPPED, never sent.
  * live submission requires ``config.is_live`` (mode: live AND env gate).
  * the TradingClient is created with paper=True unless live is authorized.
"""

from __future__ import annotations

import logging

from tinywarren.broker.base import ExecutionClient
from tinywarren.config import Config
from tinywarren.models import (
    ExecStatus,
    ExecutionReport,
    ExecutionResult,
    OrderSide,
    OrderType,
    Position,
    PortfolioState,
    TradeInstruction,
)

log = logging.getLogger(__name__)


class AlpacaBroker(ExecutionClient):
    def __init__(self, config: Config):
        self.config = config
        from alpaca.trading.client import TradingClient

        self._client = TradingClient(
            api_key=config.secrets.alpaca_api_key,
            secret_key=config.secrets.alpaca_secret_key,
            paper=config.alpaca_paper,
        )
        log.info(
            "AlpacaBroker ready (mode=%s, paper=%s, dry_run=%s)",
            "live" if config.is_live else "paper",
            config.alpaca_paper,
            config.dry_run,
        )

    # ------------------------------------------------------------------ #
    def is_market_open(self) -> bool:
        try:
            return bool(self._client.get_clock().is_open)
        except Exception as exc:
            log.warning("could not fetch market clock (%s); assuming closed", exc)
            return False

    # ------------------------------------------------------------------ #
    def get_portfolio_state(self) -> PortfolioState:
        acct = self._client.get_account()
        positions = self._client.get_all_positions()
        pos_map: dict[str, Position] = {}
        for p in positions:
            pos_map[p.symbol] = Position(
                symbol=p.symbol,
                qty=float(p.qty),
                avg_entry_price=float(p.avg_entry_price),
                current_price=float(p.current_price),
                market_value=float(p.market_value),
                unrealized_pl=float(p.unrealized_pl),
                unrealized_plpc=float(p.unrealized_plpc),
            )
        return PortfolioState(
            cash=float(acct.cash),
            equity=float(acct.equity),
            buying_power=float(acct.buying_power),
            positions=pos_map,
        )

    # ------------------------------------------------------------------ #
    def execute(self, trades: list[TradeInstruction]) -> ExecutionReport:
        report = ExecutionReport(dry_run=self.config.dry_run)
        for t in trades:
            if self.config.dry_run:
                report.results.append(
                    ExecutionResult(
                        instruction=t,
                        status=ExecStatus.SKIPPED,
                        message="dry_run: not submitted",
                    )
                )
                log.info("[dry_run] would %s %s %s", t.side.value, t.qty, t.symbol)
                continue
            report.results.append(self._submit_one(t))
        return report

    def _submit_one(self, t: TradeInstruction) -> ExecutionResult:
        from alpaca.trading.enums import OrderSide as AOrderSide
        from alpaca.trading.enums import TimeInForce
        from alpaca.trading.requests import LimitOrderRequest, MarketOrderRequest

        side = AOrderSide.BUY if t.side == OrderSide.BUY else AOrderSide.SELL
        try:
            if t.type == OrderType.LIMIT:
                if t.limit_price is None:
                    raise ValueError("limit order missing limit_price")
                req = LimitOrderRequest(
                    symbol=t.symbol,
                    qty=t.qty,
                    side=side,
                    time_in_force=TimeInForce.DAY,
                    limit_price=t.limit_price,
                )
            else:
                req = MarketOrderRequest(
                    symbol=t.symbol,
                    qty=t.qty,
                    side=side,
                    time_in_force=TimeInForce.DAY,
                )
            order = self._client.submit_order(req)
            filled_qty = float(order.filled_qty or 0)
            avg = float(order.filled_avg_price) if order.filled_avg_price else None
            status = self._map_status(str(order.status))
            log.info("submitted %s %s %s -> %s", t.side.value, t.qty, t.symbol, status.value)
            return ExecutionResult(
                instruction=t,
                status=status,
                order_id=str(order.id),
                filled_qty=filled_qty,
                filled_avg_price=avg,
                message=str(order.status),
            )
        except Exception as exc:
            log.error("order failed for %s: %s", t.symbol, exc)
            return ExecutionResult(
                instruction=t, status=ExecStatus.ERROR, message=str(exc)
            )

    @staticmethod
    def _map_status(raw: str) -> ExecStatus:
        raw = raw.lower()
        if "partial" in raw:
            return ExecStatus.PARTIALLY_FILLED
        if "filled" in raw:
            return ExecStatus.FILLED
        if "reject" in raw or "cancel" in raw:
            return ExecStatus.REJECTED
        return ExecStatus.ACCEPTED
