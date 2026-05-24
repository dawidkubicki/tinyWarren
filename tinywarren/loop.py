"""Component 6: the orchestrator / main loop.

Wires every layer together for one iteration and (optionally) on a schedule:

  fetch market + portfolio
    -> build LLM context (incl. recent Gemini insights & trade history)
    -> LLM decides: ASK_GEMINI / PROPOSE_TRADES / HOLD
    -> if ASK_GEMINI: query Gemini, store it, ask LLM to refine into a plan
    -> deterministic strategy turns the plan into risk-checked orders
    -> execution submits (or, in dry_run, logs) the orders
    -> everything is persisted to SQLite

The loop is defensive: any layer failing degrades to "do nothing this tick"
rather than crashing the process.
"""

from __future__ import annotations

import logging
import signal
import time
from typing import Optional

from tinywarren.broker import AlpacaBroker
from tinywarren.broker.base import ExecutionClient
from tinywarren.config import Config
from tinywarren.data import MarketDataClient
from tinywarren.gemini import get_gemini_client
from tinywarren.llm import LLMOrchestrator
from tinywarren.models import (
    ExecutionReport,
    LLMAction,
    MarketSnapshot,
    PortfolioState,
    RefinedPlan,
)
from tinywarren.storage import Storage
from tinywarren.strategy import StrategyEngine

log = logging.getLogger(__name__)


class TradingLoop:
    def __init__(self, config: Config):
        self.config = config
        self.data = MarketDataClient(config)
        self.broker: ExecutionClient = AlpacaBroker(config)
        self.llm = LLMOrchestrator(config)
        self.gemini = get_gemini_client(config)
        self.strategy = StrategyEngine(config.strategy, config.watchlist)
        self.storage = Storage(config.storage.db_path)
        self.run_id = self.storage.start_run(
            mode="live" if config.is_live else "paper",
            dry_run=config.dry_run,
            config_json=config.model_dump_json(exclude={"secrets"}),
        )
        self._stop = False
        log.info("run %s started", self.run_id)

    # ------------------------------------------------------------------ #
    def run_once(self) -> Optional[ExecutionReport]:
        """Execute a single iteration. Returns the execution report (or None)."""
        # 1. Ground truth.
        market = self.data.get_snapshot()
        portfolio = self.broker.get_portfolio_state()

        # 2. Context for the brain.
        context = self.llm.build_context(
            market,
            portfolio,
            recent_gemini=self.storage.recent_gemini(limit=3),
            recent_orders=self.storage.recent_orders(limit=10),
        )

        # 3. First-stage decision.
        decision = self.llm.decide(context)

        # 4. Resolve into a concrete plan.
        plan, gemini_used = self._resolve_plan(context, decision)

        # 5. Deterministic sizing + risk.
        trades = self.strategy.generate_trades(market, portfolio, plan)
        log.info("strategy produced %d trade(s)", len(trades))

        # 6. Execute (or dry-run).
        report = self.broker.execute(trades) if trades else ExecutionReport(dry_run=self.config.dry_run)

        # 7. Persist everything.
        self.storage.log_iteration(
            self.run_id,
            market=market,
            portfolio=portfolio,
            decision=decision,
            refined=plan,
            execution=report,
            note="gemini_consulted" if gemini_used else "",
        )
        return report

    def _resolve_plan(self, context: dict, decision) -> tuple[RefinedPlan, bool]:
        max_gross = self.config.strategy.max_gross_exposure
        if decision.action == LLMAction.ASK_GEMINI and decision.prompt and self.config.gemini.enabled:
            log.info("asking Gemini: %s", decision.prompt[:100])
            try:
                answer = self.gemini.ask(decision.prompt)
            except Exception as exc:
                log.warning("Gemini ask failed (%s); refining with empty note", exc)
                answer = ""
            if answer:
                self.storage.log_gemini(self.run_id, decision.prompt, answer)
            return self.llm.refine(context, answer), bool(answer)

        if decision.action == LLMAction.PROPOSE_TRADES:
            return self.llm.decision_to_plan(decision, max_gross), False

        # HOLD, or ASK_GEMINI requested while Gemini disabled.
        return RefinedPlan(notes=f"hold ({decision.action.value})"), False

    # ------------------------------------------------------------------ #
    def run_forever(self) -> None:
        self._install_signal_handlers()
        interval = self.config.loop.interval_seconds
        max_iter = self.config.loop.max_iterations
        n = 0
        while not self._stop:
            n += 1
            try:
                if self.config.loop.market_hours_only and not self._market_open():
                    log.info("market closed; skipping iteration %d", n)
                else:
                    self.run_once()
            except Exception:
                log.exception("iteration %d failed; continuing", n)

            if max_iter is not None and n >= max_iter:
                log.info("reached max_iterations=%d; stopping", max_iter)
                break
            self._sleep(interval)
        self.shutdown()

    def _market_open(self) -> bool:
        opener = getattr(self.broker, "is_market_open", None)
        return opener() if callable(opener) else True

    def _sleep(self, seconds: int) -> None:
        end = time.time() + seconds
        while time.time() < end and not self._stop:
            time.sleep(min(1.0, end - time.time()))

    def _install_signal_handlers(self) -> None:
        def handler(signum, _frame):
            log.info("signal %s received; finishing loop", signum)
            self._stop = True

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, handler)
            except ValueError:
                pass  # not in main thread

    def shutdown(self) -> None:
        log.info("shutting down run %s", self.run_id)
        try:
            self.gemini.close()
        finally:
            self.storage.close()
