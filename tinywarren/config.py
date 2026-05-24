"""Configuration: YAML for behaviour, environment for secrets.

The live-trading gate lives here and is intentionally strict: submitting real
orders requires BOTH ``mode: live`` in the YAML AND env ``TINYWARREN_ALLOW_LIVE=yes``.
Anything else resolves to paper trading.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

PAPER_BASE_URL = "https://paper-api.alpaca.markets"
LIVE_BASE_URL = "https://api.alpaca.markets"


class LoopConfig(BaseModel):
    interval_seconds: int = 900
    market_hours_only: bool = True
    max_iterations: Optional[int] = None


class DataConfig(BaseModel):
    bar_timeframe: str = "1Day"
    lookback_days: int = 90
    feed: str = "iex"


class LLMConfig(BaseModel):
    enabled: bool = True
    base_url: str = "http://localhost:11434"
    model: str = "llama3.1"
    temperature: float = 0.2
    timeout_seconds: int = 120
    num_ctx: int = 8192


class GeminiConfig(BaseModel):
    enabled: bool = False
    user_data_dir: str = "~/.tinywarren/gemini-profile"
    headless: bool = False
    timeout_seconds: int = 120
    url: str = "https://gemini.google.com/app"

    @property
    def resolved_user_data_dir(self) -> Path:
        return Path(self.user_data_dir).expanduser()


class StrategyConfig(BaseModel):
    long_only: bool = True
    max_gross_exposure: float = 0.60
    max_position_weight: float = 0.20
    min_trade_notional: float = 50.0
    cash_reserve_pct: float = 0.05
    stop_loss_pct: float = 0.08
    rebalance_threshold: float = 0.03
    allow_fractional: bool = False


class StorageConfig(BaseModel):
    db_path: str = "tinywarren.db"


class Secrets(BaseModel):
    alpaca_api_key: str = ""
    alpaca_secret_key: str = ""
    alpaca_base_url_override: Optional[str] = None
    allow_live: bool = False
    ollama_base_url_override: Optional[str] = None


class Config(BaseModel):
    mode: str = "paper"  # paper | live
    dry_run: bool = True
    watchlist: list[str] = Field(default_factory=list)
    loop: LoopConfig = Field(default_factory=LoopConfig)
    data: DataConfig = Field(default_factory=DataConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    gemini: GeminiConfig = Field(default_factory=GeminiConfig)
    strategy: StrategyConfig = Field(default_factory=StrategyConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    secrets: Secrets = Field(default_factory=Secrets)

    # ----- derived / safety -----
    @property
    def is_live(self) -> bool:
        """True only when BOTH the YAML mode and the env gate authorize live."""
        return self.mode.lower() == "live" and self.secrets.allow_live

    @property
    def alpaca_base_url(self) -> str:
        if self.secrets.alpaca_base_url_override:
            return self.secrets.alpaca_base_url_override
        return LIVE_BASE_URL if self.is_live else PAPER_BASE_URL

    @property
    def alpaca_paper(self) -> bool:
        return not self.is_live

    @property
    def ollama_base_url(self) -> str:
        return self.secrets.ollama_base_url_override or self.llm.base_url

    def validate_runtime(self) -> list[str]:
        """Return a list of human-readable problems; empty == good to run."""
        problems: list[str] = []
        if not self.watchlist:
            problems.append("watchlist is empty")
        if not self.secrets.alpaca_api_key or not self.secrets.alpaca_secret_key:
            problems.append("ALPACA_API_KEY / ALPACA_SECRET_KEY missing in .env")
        if self.mode.lower() == "live" and not self.secrets.allow_live:
            problems.append(
                "mode is 'live' but TINYWARREN_ALLOW_LIVE != yes -> refusing. "
                "Set the env var to confirm live trading, or switch mode to paper."
            )
        if self.strategy.max_gross_exposure > 1.0:
            problems.append("strategy.max_gross_exposure > 1.0 (would imply leverage)")
        return problems


def _load_secrets() -> Secrets:
    load_dotenv()  # reads .env if present; no-op otherwise
    allow = os.getenv("TINYWARREN_ALLOW_LIVE", "").strip().lower() in ("yes", "true", "1")
    return Secrets(
        alpaca_api_key=os.getenv("ALPACA_API_KEY", "").strip(),
        alpaca_secret_key=os.getenv("ALPACA_SECRET_KEY", "").strip(),
        alpaca_base_url_override=(os.getenv("ALPACA_BASE_URL") or None),
        allow_live=allow,
        ollama_base_url_override=(os.getenv("OLLAMA_BASE_URL") or None),
    )


def load_config(path: str | os.PathLike = "config.yaml") -> Config:
    """Load YAML config + env secrets into a validated ``Config``."""
    p = Path(path)
    raw: dict = {}
    if p.exists():
        raw = yaml.safe_load(p.read_text()) or {}
    cfg = Config(**raw)
    cfg.secrets = _load_secrets()
    return cfg
