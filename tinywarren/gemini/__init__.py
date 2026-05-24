from tinywarren.gemini.base import GeminiClient, NullGeminiClient

__all__ = ["GeminiClient", "NullGeminiClient", "get_gemini_client"]


def get_gemini_client(config) -> GeminiClient:
    """Factory: real Playwright client if enabled, else a no-op."""
    if not config.gemini.enabled:
        return NullGeminiClient()
    # Imported lazily so Playwright is only required when actually enabled.
    from tinywarren.gemini.playwright_client import PlaywrightGeminiClient

    return PlaywrightGeminiClient(config)
