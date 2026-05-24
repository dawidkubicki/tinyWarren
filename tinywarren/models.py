"""Shared data models passed between layers.

These are the *contract* between components. The market-data layer produces
``MarketSnapshot``; the broker produces ``PortfolioState``; the LLM produces
``LLMDecision`` / ``RefinedPlan``; the strategy produces ``TradeInstruction``
lists; execution produces an ``ExecutionReport``. Using pydantic gives us free
validation when parsing untrusted LLM JSON.
"""

from __future__ import annotations

import statistics
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- #
# Market data
# --------------------------------------------------------------------------- #
class Bar(BaseModel):
    symbol: str
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    vwap: Optional[float] = None
    trade_count: Optional[int] = None


class Quote(BaseModel):
    symbol: str
    timestamp: datetime
    bid_price: float
    ask_price: float
    bid_size: float = 0.0
    ask_size: float = 0.0

    @property
    def mid(self) -> float:
        if self.bid_price > 0 and self.ask_price > 0:
            return (self.bid_price + self.ask_price) / 2
        return self.ask_price or self.bid_price


class SymbolSnapshot(BaseModel):
    """Per-symbol view: latest quote, recent bars, and derived indicators.

    Indicators are computed deterministically from ``bars`` so the LLM and the
    strategy see the exact same numbers.
    """

    symbol: str
    latest_quote: Optional[Quote] = None
    bars: list[Bar] = Field(default_factory=list)

    # Derived (filled by ``compute_indicators``).
    last_price: Optional[float] = None
    sma_short: Optional[float] = None
    sma_long: Optional[float] = None
    return_pct_period: Optional[float] = None  # close vs first bar in window
    daily_return_pct: Optional[float] = None   # last close vs previous close
    volatility_pct: Optional[float] = None     # stdev of daily returns
    avg_volume: Optional[float] = None

    def compute_indicators(self, short: int = 10, long: int = 30) -> "SymbolSnapshot":
        closes = [b.close for b in self.bars]
        vols = [b.volume for b in self.bars]
        if not closes:
            return self
        self.last_price = self.latest_quote.mid if self.latest_quote else closes[-1]
        if len(closes) >= short:
            self.sma_short = sum(closes[-short:]) / short
        if len(closes) >= long:
            self.sma_long = sum(closes[-long:]) / long
        if len(closes) >= 2:
            self.daily_return_pct = (closes[-1] / closes[-2] - 1) * 100
            self.return_pct_period = (closes[-1] / closes[0] - 1) * 100
            rets = [closes[i] / closes[i - 1] - 1 for i in range(1, len(closes))]
            if len(rets) >= 2:
                self.volatility_pct = statistics.pstdev(rets) * 100
        if vols:
            self.avg_volume = sum(vols) / len(vols)
        return self

    def llm_view(self) -> dict:
        """Compact dict for the LLM prompt (omit the full bar series)."""
        return {
            "symbol": self.symbol,
            "last_price": _round(self.last_price),
            "sma_short": _round(self.sma_short),
            "sma_long": _round(self.sma_long),
            "daily_return_pct": _round(self.daily_return_pct),
            "return_pct_period": _round(self.return_pct_period),
            "volatility_pct": _round(self.volatility_pct),
            "avg_volume": _round(self.avg_volume, 0),
        }


class MarketSnapshot(BaseModel):
    timestamp: datetime = Field(default_factory=utcnow)
    symbols: dict[str, SymbolSnapshot] = Field(default_factory=dict)

    def llm_view(self) -> dict:
        return {
            "as_of": self.timestamp.isoformat(),
            "symbols": [s.llm_view() for s in self.symbols.values()],
        }


# --------------------------------------------------------------------------- #
# Portfolio
# --------------------------------------------------------------------------- #
class Position(BaseModel):
    symbol: str
    qty: float
    avg_entry_price: float
    current_price: float
    market_value: float
    unrealized_pl: float
    unrealized_plpc: float  # fraction, e.g. -0.08 == -8%


class PortfolioState(BaseModel):
    timestamp: datetime = Field(default_factory=utcnow)
    cash: float
    equity: float
    buying_power: float
    positions: dict[str, Position] = Field(default_factory=dict)

    def position_qty(self, symbol: str) -> float:
        p = self.positions.get(symbol)
        return p.qty if p else 0.0

    def llm_view(self) -> dict:
        return {
            "cash": _round(self.cash),
            "equity": _round(self.equity),
            "buying_power": _round(self.buying_power),
            "positions": [
                {
                    "symbol": p.symbol,
                    "qty": p.qty,
                    "market_value": _round(p.market_value),
                    "unrealized_plpc": _round(p.unrealized_plpc * 100),
                }
                for p in self.positions.values()
            ],
        }


# --------------------------------------------------------------------------- #
# Orders / execution
# --------------------------------------------------------------------------- #
class OrderSide(str, Enum):
    BUY = "buy"
    SELL = "sell"


class OrderType(str, Enum):
    MARKET = "market"
    LIMIT = "limit"


class TradeInstruction(BaseModel):
    symbol: str
    side: OrderSide
    qty: float
    type: OrderType = OrderType.MARKET
    limit_price: Optional[float] = None
    reason: str = ""

    @field_validator("qty")
    @classmethod
    def _positive_qty(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("qty must be > 0")
        return v


class ExecStatus(str, Enum):
    FILLED = "filled"
    PARTIALLY_FILLED = "partially_filled"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    SKIPPED = "skipped"  # dry-run or risk-vetoed
    ERROR = "error"


class ExecutionResult(BaseModel):
    instruction: TradeInstruction
    status: ExecStatus
    order_id: Optional[str] = None
    filled_qty: float = 0.0
    filled_avg_price: Optional[float] = None
    message: str = ""


class ExecutionReport(BaseModel):
    timestamp: datetime = Field(default_factory=utcnow)
    dry_run: bool = True
    results: list[ExecutionResult] = Field(default_factory=list)

    @property
    def submitted(self) -> list[ExecutionResult]:
        return [r for r in self.results if r.status not in (ExecStatus.SKIPPED, ExecStatus.ERROR, ExecStatus.REJECTED)]


# --------------------------------------------------------------------------- #
# LLM outputs (the "brain" produces plans, never orders)
# --------------------------------------------------------------------------- #
class LLMAction(str, Enum):
    ASK_GEMINI = "ASK_GEMINI"
    PROPOSE_TRADES = "PROPOSE_TRADES"
    HOLD = "HOLD"


class Signal(BaseModel):
    """A soft, directional view on a symbol. NOT a quantity."""

    symbol: str
    direction: str = "flat"  # long | flat (short only if long_only=false)
    conviction: float = 0.5  # 0..1

    @field_validator("conviction")
    @classmethod
    def _clamp(cls, v: float) -> float:
        return max(0.0, min(1.0, v))


class LLMDecision(BaseModel):
    """First-stage decision: what tool to use / whether to trade."""

    action: LLMAction
    rationale: str = ""
    prompt: Optional[str] = None       # used when action == ASK_GEMINI
    signals: list[Signal] = Field(default_factory=list)


class RefinedPlan(BaseModel):
    """Second-stage plan after (optionally) consulting Gemini.

    This is the deterministic strategy's input. It expresses *intent*
    (rankings, bias, exposure appetite) — not share counts.
    """

    target_bias: str = "neutral"
    max_gross_exposure: float = 0.5
    signals: list[Signal] = Field(default_factory=list)
    notes: str = ""

    @field_validator("max_gross_exposure")
    @classmethod
    def _clamp_exposure(cls, v: float) -> float:
        return max(0.0, min(1.0, v))


def _round(v: Optional[float], digits: int = 2) -> Optional[float]:
    return round(v, digits) if isinstance(v, (int, float)) else v
