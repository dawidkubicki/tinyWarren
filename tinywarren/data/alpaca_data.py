"""Component 1: market-data layer.

Wraps Alpaca's market-data API (``alpaca-py``) and returns the normalized
models in :mod:`tinywarren.models`. The rest of the system never imports
``alpaca`` directly for data — only this module does, so swapping the provider
later means rewriting one file.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

from tinywarren.config import Config
from tinywarren.models import Bar, MarketSnapshot, Quote, SymbolSnapshot

log = logging.getLogger(__name__)

# Map our config strings to Alpaca TimeFrame objects lazily (import inside
# methods) so the package imports cleanly even if alpaca-py isn't installed yet.


def _timeframe(spec: str):
    from alpaca.data.timeframe import TimeFrame, TimeFrameUnit

    table = {
        "1Min": TimeFrame(1, TimeFrameUnit.Minute),
        "5Min": TimeFrame(5, TimeFrameUnit.Minute),
        "15Min": TimeFrame(15, TimeFrameUnit.Minute),
        "1Hour": TimeFrame(1, TimeFrameUnit.Hour),
        "1Day": TimeFrame(1, TimeFrameUnit.Day),
    }
    if spec not in table:
        raise ValueError(f"Unsupported bar_timeframe: {spec!r}")
    return table[spec]


class MarketDataClient:
    def __init__(self, config: Config):
        self.config = config
        from alpaca.data.historical import StockHistoricalDataClient

        self._client = StockHistoricalDataClient(
            api_key=config.secrets.alpaca_api_key,
            secret_key=config.secrets.alpaca_secret_key,
        )

    # ------------------------------------------------------------------ #
    def get_recent_bars(
        self,
        symbols: Iterable[str],
        timeframe: Optional[str] = None,
        lookback_days: Optional[int] = None,
    ) -> dict[str, list[Bar]]:
        from alpaca.data.requests import StockBarsRequest

        symbols = list(symbols)
        tf = _timeframe(timeframe or self.config.data.bar_timeframe)
        days = lookback_days or self.config.data.lookback_days
        start = datetime.now(timezone.utc) - timedelta(days=days)

        req = StockBarsRequest(
            symbol_or_symbols=symbols,
            timeframe=tf,
            start=start,
            feed=self.config.data.feed,
        )
        resp = self._client.get_stock_bars(req)

        out: dict[str, list[Bar]] = {s: [] for s in symbols}
        # resp.data is dict[symbol -> list[BarSet]]
        for sym, bars in resp.data.items():
            out[sym] = [
                Bar(
                    symbol=sym,
                    timestamp=b.timestamp,
                    open=b.open,
                    high=b.high,
                    low=b.low,
                    close=b.close,
                    volume=b.volume,
                    vwap=getattr(b, "vwap", None),
                    trade_count=getattr(b, "trade_count", None),
                )
                for b in bars
            ]
        return out

    def get_latest_quotes(self, symbols: Iterable[str]) -> dict[str, Quote]:
        from alpaca.data.requests import StockLatestQuoteRequest

        symbols = list(symbols)
        req = StockLatestQuoteRequest(
            symbol_or_symbols=symbols, feed=self.config.data.feed
        )
        resp = self._client.get_stock_latest_quote(req)
        out: dict[str, Quote] = {}
        for sym, q in resp.items():
            out[sym] = Quote(
                symbol=sym,
                timestamp=q.timestamp,
                bid_price=q.bid_price or 0.0,
                ask_price=q.ask_price or 0.0,
                bid_size=q.bid_size or 0.0,
                ask_size=q.ask_size or 0.0,
            )
        return out

    def get_snapshot(self, symbols: Optional[Iterable[str]] = None) -> MarketSnapshot:
        """Bars + latest quotes + derived indicators for the watchlist."""
        symbols = list(symbols or self.config.watchlist)
        bars = self.get_recent_bars(symbols)
        try:
            quotes = self.get_latest_quotes(symbols)
        except Exception as exc:  # quotes can fail outside market hours / on free feed
            log.warning("latest quotes unavailable (%s); falling back to last bar", exc)
            quotes = {}

        snapshot = MarketSnapshot()
        for sym in symbols:
            ss = SymbolSnapshot(
                symbol=sym,
                latest_quote=quotes.get(sym),
                bars=bars.get(sym, []),
            ).compute_indicators()
            snapshot.symbols[sym] = ss
        return snapshot
