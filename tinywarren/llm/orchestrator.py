"""Component 3: the LLM orchestrator ("brain").

It builds the context object, asks the local model for a first-stage decision,
and (after optional Gemini research) for a refined plan. It validates every
model response against the pydantic schemas and degrades gracefully to HOLD /
a neutral plan if the LLM is unavailable or emits garbage — the deterministic
strategy downstream is what actually keeps risk in check.
"""

from __future__ import annotations

import logging
from typing import Optional

from tinywarren.config import Config
from tinywarren.llm.ollama_client import OllamaClient, OllamaError
from tinywarren.llm.prompts import (
    DECISION_SYSTEM,
    REFINE_SYSTEM,
    decision_user_prompt,
    refine_user_prompt,
)
from tinywarren.models import (
    LLMAction,
    LLMDecision,
    MarketSnapshot,
    PortfolioState,
    RefinedPlan,
)

log = logging.getLogger(__name__)


class LLMOrchestrator:
    def __init__(self, config: Config):
        self.config = config
        self.client = OllamaClient(
            base_url=config.ollama_base_url,
            model=config.llm.model,
            temperature=config.llm.temperature,
            timeout=config.llm.timeout_seconds,
            num_ctx=config.llm.num_ctx,
        )

    # ------------------------------------------------------------------ #
    def build_context(
        self,
        market: MarketSnapshot,
        portfolio: PortfolioState,
        recent_gemini: Optional[list[dict]] = None,
        recent_orders: Optional[list[dict]] = None,
    ) -> dict:
        return {
            "market_snapshot": market.llm_view(),
            "portfolio_state": portfolio.llm_view(),
            "recent_gemini_insights": recent_gemini or [],
            "trade_history_last_N": recent_orders or [],
            "constraints": {
                "long_only": self.config.strategy.long_only,
                "max_gross_exposure": self.config.strategy.max_gross_exposure,
                "tradable_symbols": self.config.watchlist,
            },
        }

    # ------------------------------------------------------------------ #
    def decide(self, context: dict) -> LLMDecision:
        if not self.config.llm.enabled:
            return LLMDecision(action=LLMAction.HOLD, rationale="LLM disabled in config")
        try:
            raw = self.client.chat_json(DECISION_SYSTEM, decision_user_prompt(context))
            decision = LLMDecision.model_validate(raw)
            log.info("LLM decision: %s (%s)", decision.action.value, decision.rationale[:80])
            return decision
        except (OllamaError, ValueError) as exc:
            log.warning("LLM decide() failed (%s); defaulting to HOLD", exc)
            return LLMDecision(action=LLMAction.HOLD, rationale=f"fallback: {exc}")

    def refine(self, context: dict, gemini_answer: str) -> RefinedPlan:
        try:
            raw = self.client.chat_json(
                REFINE_SYSTEM, refine_user_prompt(context, gemini_answer)
            )
            plan = RefinedPlan.model_validate(raw)
            log.info("LLM refined plan: bias=%s exposure=%.2f", plan.target_bias, plan.max_gross_exposure)
            return plan
        except (OllamaError, ValueError) as exc:
            log.warning("LLM refine() failed (%s); neutral plan", exc)
            return RefinedPlan(notes=f"fallback: {exc}")

    @staticmethod
    def decision_to_plan(decision: LLMDecision, max_gross: float) -> RefinedPlan:
        """When we skip Gemini, turn a PROPOSE_TRADES decision straight into a plan."""
        return RefinedPlan(
            target_bias="from_decision",
            max_gross_exposure=max_gross,
            signals=decision.signals,
            notes=decision.rationale,
        )
