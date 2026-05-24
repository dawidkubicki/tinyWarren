from datetime import timedelta

from tinywarren.models import (
    Bar,
    LLMDecision,
    Quote,
    RefinedPlan,
    Signal,
    SymbolSnapshot,
    utcnow,
)


def _bars(symbol, closes):
    t0 = utcnow()
    return [
        Bar(symbol=symbol, timestamp=t0 + timedelta(days=i),
            open=c, high=c, low=c, close=c, volume=1000 + i)
        for i, c in enumerate(closes)
    ]


def test_indicators_basic():
    closes = list(range(1, 41))  # 1..40, steadily rising
    ss = SymbolSnapshot(symbol="X", bars=_bars("X", closes)).compute_indicators(short=10, long=30)
    assert ss.last_price == 40
    assert ss.sma_short == sum(range(31, 41)) / 10
    assert ss.sma_long == sum(range(11, 41)) / 30
    assert ss.daily_return_pct is not None and ss.daily_return_pct > 0
    assert ss.volatility_pct is not None


def test_indicators_empty_is_safe():
    ss = SymbolSnapshot(symbol="X").compute_indicators()
    assert ss.last_price is None
    assert ss.sma_short is None


def test_quote_mid():
    q = Quote(symbol="X", timestamp=utcnow(), bid_price=99.0, ask_price=101.0)
    assert q.mid == 100.0


def test_signal_conviction_clamped():
    assert Signal(symbol="X", conviction=5.0).conviction == 1.0
    assert Signal(symbol="X", conviction=-1.0).conviction == 0.0


def test_refined_plan_exposure_clamped():
    assert RefinedPlan(max_gross_exposure=2.0).max_gross_exposure == 1.0


def test_llm_decision_parses_from_dict():
    raw = {
        "action": "PROPOSE_TRADES",
        "rationale": "tech momentum",
        "signals": [{"symbol": "AAPL", "direction": "long", "conviction": 0.8}],
    }
    d = LLMDecision.model_validate(raw)
    assert d.action.value == "PROPOSE_TRADES"
    assert d.signals[0].symbol == "AAPL"
