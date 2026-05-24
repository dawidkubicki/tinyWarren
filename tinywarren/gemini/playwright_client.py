"""Component 2: Gemini web client via Playwright.

This automates the Gemini web app with a *persistent* Chromium profile so you
stay logged into your Google account between runs.

CAVEATS (read before enabling):
  * Automating the Gemini web UI may violate Google's Terms of Service. Prefer
    the official Gemini API for anything serious; this path exists because it
    was an explicit design requirement.
  * The DOM selectors below are best-effort and WILL break when Google changes
    their markup. They're centralized here so you only fix one place.
  * First run MUST be headed (headless: false) so you can complete Google login
    in the opened window. After that the saved profile keeps you signed in.

Setup:
  pip install playwright && playwright install chromium
"""

from __future__ import annotations

import logging
import time

from tinywarren.config import Config
from tinywarren.gemini.base import GeminiClient

log = logging.getLogger(__name__)

# Best-effort selectors. Update here if Gemini's DOM changes.
_INPUT_SELECTORS = [
    "div.ql-editor[contenteditable='true']",
    "rich-textarea div[contenteditable='true']",
    "textarea",
]
_RESPONSE_SELECTORS = [
    "message-content",
    "div.markdown",
    "div.response-content",
]


class PlaywrightGeminiClient(GeminiClient):
    def __init__(self, config: Config):
        self.config = config
        self.cfg = config.gemini
        self._pw = None
        self._context = None
        self._page = None

    # ------------------------------------------------------------------ #
    def _ensure_started(self) -> None:
        if self._page is not None:
            return
        from playwright.sync_api import sync_playwright

        self.cfg.resolved_user_data_dir.mkdir(parents=True, exist_ok=True)
        self._pw = sync_playwright().start()
        # Persistent context keeps cookies/login across runs.
        self._context = self._pw.chromium.launch_persistent_context(
            user_data_dir=str(self.cfg.resolved_user_data_dir),
            headless=self.cfg.headless,
            args=["--disable-blink-features=AutomationControlled"],
        )
        self._page = self._context.new_page()
        self._page.goto(self.cfg.url, wait_until="domcontentloaded")
        log.info("Gemini page loaded. If first run, log into Google in the window.")

    def _find_input(self):
        for sel in _INPUT_SELECTORS:
            el = self._page.query_selector(sel)
            if el:
                return el, sel
        raise RuntimeError("Could not locate Gemini input box (selectors stale?)")

    def _response_count(self) -> int:
        for sel in _RESPONSE_SELECTORS:
            els = self._page.query_selector_all(sel)
            if els:
                return len(els)
        return 0

    def _read_latest_response(self) -> str:
        for sel in _RESPONSE_SELECTORS:
            els = self._page.query_selector_all(sel)
            if els:
                return (els[-1].inner_text() or "").strip()
        return ""

    # ------------------------------------------------------------------ #
    def ask(self, prompt: str) -> str:
        self._ensure_started()
        timeout = self.cfg.timeout_seconds

        before = self._response_count()
        box, _sel = self._find_input()
        box.click()
        self._page.keyboard.type(prompt)
        self._page.keyboard.press("Enter")

        # Wait until a new response element appears.
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._response_count() > before:
                break
            time.sleep(0.5)
        else:
            raise TimeoutError("Gemini did not produce a new response in time")

        # Wait for the answer text to stop growing (generation finished).
        last_text = ""
        stable_for = 0.0
        while time.time() < deadline:
            text = self._read_latest_response()
            if text and text == last_text:
                stable_for += 0.5
                if stable_for >= 2.0:  # ~2s with no change == done
                    break
            else:
                stable_for = 0.0
                last_text = text
            time.sleep(0.5)

        return last_text

    def close(self) -> None:
        try:
            if self._context:
                self._context.close()
            if self._pw:
                self._pw.stop()
        finally:
            self._page = self._context = self._pw = None
