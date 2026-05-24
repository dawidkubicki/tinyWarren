import os

from tinywarren.config import Config, Secrets, load_config


def _cfg(mode, allow_live):
    c = Config(mode=mode, watchlist=["AAPL"])
    c.secrets = Secrets(
        alpaca_api_key="k", alpaca_secret_key="s", allow_live=allow_live
    )
    return c


def test_paper_is_default_and_not_live():
    c = _cfg("paper", allow_live=False)
    assert c.is_live is False
    assert c.alpaca_paper is True
    assert "paper-api" in c.alpaca_base_url
    assert c.validate_runtime() == []


def test_live_requires_env_gate():
    # mode live but gate off -> NOT live, and flagged as a problem.
    c = _cfg("live", allow_live=False)
    assert c.is_live is False
    problems = c.validate_runtime()
    assert any("TINYWARREN_ALLOW_LIVE" in p for p in problems)


def test_live_with_gate_is_live():
    c = _cfg("live", allow_live=True)
    assert c.is_live is True
    assert c.alpaca_paper is False
    assert "paper-api" not in c.alpaca_base_url


def test_missing_keys_flagged():
    c = Config(mode="paper", watchlist=["AAPL"])
    c.secrets = Secrets()  # no keys
    problems = c.validate_runtime()
    assert any("ALPACA_API_KEY" in p for p in problems)


def test_load_config_uses_defaults_when_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # no config.yaml present -> defaults
    c = load_config("config.yaml")
    assert c.mode == "paper"
    assert c.dry_run is True
