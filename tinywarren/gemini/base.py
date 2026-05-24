"""Gemini client abstraction.

The orchestrator only needs ``ask(prompt) -> str``. ``NullGeminiClient`` lets
the whole loop run when Gemini is disabled (the default), so the core trading
path never depends on browser automation.
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class GeminiClient(ABC):
    @abstractmethod
    def ask(self, prompt: str) -> str:
        """Send a prompt to Gemini and return the answer text."""

    def close(self) -> None:  # optional override
        pass


class NullGeminiClient(GeminiClient):
    """Used when gemini.enabled is false. Always returns empty research."""

    def ask(self, prompt: str) -> str:
        return ""
