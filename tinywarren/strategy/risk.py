"""Component 4: deterministic strategy & risk.

This is the only place that decides *quantities*, and it is pure/testable: given
the same snapshot, portfolio and plan it always yields the same orders. The LLM
plan provides direction + conviction + an exposure appetite; everything about
sizing and safety is enforced here.

Pipeline:
  1. Build target portfolio weights from the plan's long signals, scaled by
     conviction and capped per symbol, summing to <= effective gross exposure.
  2. Force stop-loss exits for positions below the loss threshold.
  3. Diff target vs current weights; ignore diffs under rebalance_threshold and
     trades below min_trade_notional (anti-churn).
  4. Convert dollar deltas to share counts at the current price, respecting
     whole-share and buying-power constraints.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass

from tinywarren.config import StrategyConfig
from tinywarren.models import (
    MarketSnapshot,
    OrderSide,
    OrderType,
    PortfolioState,
    RefinedPlan,
    TradeInstruction,
)

log = logging.getLogger(__name__)


@dataclass
class _Target:
    symbol: str
    weight: float  # fraction of equity
    price: float


class StrategyEngine:
    def __init__(self, config: StrategyConfig, watchlist: list[str]):
        self.cfg = config
        self.watchlist = set(watchlist)

    # ------------------------------------------------------------------ #
    def generate_trades(
        self,
        market: MarketSnapshot,
        portfolio: PortfolioState,
        plan: RefinedPlan,
    ) -> list[TradeInstruction]:
        equity = portfolio.equity
        if equity <= 0:
            log.warning("non-positive equity (%s); no trades", equity)
            return []

        targets = self._target_weights(market, plan)
        target_weight = {t.symbol: t.weight for t in targets}
        price_of = {t.symbol: t.price for t in targets}

        trades: list[TradeInstruction] = []
        stop_loss_symbols = self._stop_loss_exits(portfolio, market, trades)

        # Current weights for everything we hold or target.
        symbols = set(target_weight) | set(portfolio.positions)
        deployable_cash = portfolio.cash - equity * self.cfg.cash_reserve_pct

        for sym in sorted(symbols):
            if sym in stop_loss_symbols:
                continue  # already handled by stop-loss
            cur_pos = portfolio.positions.get(sym)
            cur_val = cur_pos.market_value if cur_pos else 0.0
            cur_weight = cur_val / equity
            tgt_weight = target_weight.get(sym, 0.0)

            diff_weight = tgt_weight - cur_weight
            if abs(diff_weight) < self.cfg.rebalance_threshold:
                continue

            delta_dollars = diff_weight * equity
            if abs(delta_dollars) < self.cfg.min_trade_notional:
                continue

            price = price_of.get(sym) or self._price(market, sym) or (
                cur_pos.current_price if cur_pos else 0.0
            )
            if not price or price <= 0:
                log.warning("no price for %s; skipping", sym)
                continue

            if delta_dollars > 0:  # BUY
                if delta_dollars > deployable_cash:
                    delta_dollars = max(0.0, deployable_cash)
                qty = self._to_qty(delta_dollars, price)
                if qty <= 0:
                    continue
                deployable_cash -= qty * price
                trades.append(
                    TradeInstruction(
                        symbol=sym,
                        side=OrderSide.BUY,
                        qty=qty,
                        type=OrderType.MARKET,
                        reason=f"rebalance to {tgt_weight:.0%} (from {cur_weight:.0%})",
                    )
                )
            else:  # SELL (reduce / exit) — only what we hold
                sell_dollars = min(-delta_dollars, cur_val)
                qty = self._to_qty(sell_dollars, price)
                qty = min(qty, abs(cur_pos.qty)) if cur_pos else qty
                if qty <= 0:
                    continue
                trades.append(
                    TradeInstruction(
                        symbol=sym,
                        side=OrderSide.SELL,
                        qty=qty,
                        type=OrderType.MARKET,
                        reason=f"rebalance to {tgt_weight:.0%} (from {cur_weight:.0%})",
                    )
                )
        return trades

    # ------------------------------------------------------------------ #
    def _target_weights(self, market: MarketSnapshot, plan: RefinedPlan) -> list[_Target]:
        gross = min(plan.max_gross_exposure, self.cfg.max_gross_exposure)
        cap = self.cfg.max_position_weight

        longs = []
        for s in plan.signals:
            if s.symbol not in self.watchlist:
                continue
            if self.cfg.long_only and s.direction != "long":
                continue
            if s.direction not in ("long",):  # shorts not supported yet
                continue
            price = self._price(market, s.symbol)
            if not price or price <= 0:
                continue
            longs.append((s.symbol, max(0.0, s.conviction), price))

        total_conv = sum(c for _, c, _ in longs)
        if total_conv <= 0:
            return []

        targets: list[_Target] = []
        for sym, conv, price in longs:
            w = min(cap, gross * (conv / total_conv))
            if w > 0:
                targets.append(_Target(symbol=sym, weight=w, price=price))
        return targets

    def _stop_loss_exits(
        self,
        portfolio: PortfolioState,
        market: MarketSnapshot,
        trades: list[TradeInstruction],
    ) -> set[str]:
        hit: set[str] = set()
        for sym, pos in portfolio.positions.items():
            if pos.unrealized_plpc <= -abs(self.cfg.stop_loss_pct) and pos.qty > 0:
                trades.append(
                    TradeInstruction(
                        symbol=sym,
                        side=OrderSide.SELL,
                        qty=abs(pos.qty),
                        type=OrderType.MARKET,
                        reason=f"stop-loss: down {pos.unrealized_plpc:.1%}",
                    )
                )
                hit.add(sym)
                log.info("stop-loss exit %s (down %.1f%%)", sym, pos.unrealized_plpc * 100)
        return hit

    def _to_qty(self, dollars: float, price: float) -> float:
        raw = dollars / price
        if self.cfg.allow_fractional:
            return round(raw, 4)
        # Nudge by a sub-share epsilon before flooring so floating-point dust
        # (e.g. a $2000 target landing at $1999.9999) doesn't silently drop a
        # whole share and systematically under-deploy.
        return float(math.floor(raw + 1e-6))

    @staticmethod
    def _price(market: MarketSnapshot, symbol: str) -> float | None:
        ss = market.symbols.get(symbol)
        return ss.last_price if ss else None
