"""Thin HTTP client for a local Ollama server.

Uses the native ``/api/chat`` endpoint with ``format: "json"`` so the model is
constrained to emit a JSON object. No streaming — we want the whole object.
"""

from __future__ import annotations

import json
import logging

import requests

log = logging.getLogger(__name__)


class OllamaError(RuntimeError):
    pass


class OllamaClient:
    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        model: str = "llama3.1",
        temperature: float = 0.2,
        timeout: int = 120,
        num_ctx: int = 8192,
    ):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.temperature = temperature
        self.timeout = timeout
        self.num_ctx = num_ctx

    def chat_json(self, system: str, user: str) -> dict:
        """Send a system+user turn, return the parsed JSON object."""
        payload = {
            "model": self.model,
            "format": "json",
            "stream": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "options": {
                "temperature": self.temperature,
                "num_ctx": self.num_ctx,
            },
        }
        try:
            resp = requests.post(
                f"{self.base_url}/api/chat", json=payload, timeout=self.timeout
            )
            resp.raise_for_status()
        except requests.RequestException as exc:
            raise OllamaError(f"Ollama request failed: {exc}") from exc

        content = resp.json().get("message", {}).get("content", "").strip()
        if not content:
            raise OllamaError("Ollama returned empty content")
        try:
            return json.loads(content)
        except json.JSONDecodeError as exc:
            # format:json should prevent this, but be defensive.
            raise OllamaError(f"Ollama returned non-JSON: {content[:200]!r}") from exc

    def health(self) -> bool:
        try:
            r = requests.get(f"{self.base_url}/api/tags", timeout=5)
            return r.ok
        except requests.RequestException:
            return False
