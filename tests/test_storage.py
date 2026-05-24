from tinywarren.models import (
    ExecStatus,
    ExecutionReport,
    ExecutionResult,
    OrderSide,
    TradeInstruction,
)
from tinywarren.storage import Storage


def test_run_and_order_roundtrip(tmp_path):
    db = Storage(tmp_path / "t.db")
    run_id = db.start_run(mode="paper", dry_run=True, config_json="{}")
    assert run_id

    report = ExecutionReport(
        dry_run=True,
        results=[
            ExecutionResult(
                instruction=TradeInstruction(
                    symbol="AAPL", side=OrderSide.BUY, qty=10, reason="test"
                ),
                status=ExecStatus.SKIPPED,
                message="dry_run",
            )
        ],
    )
    db.log_iteration(run_id, execution=report)

    orders = db.recent_orders()
    assert len(orders) == 1
    assert orders[0]["symbol"] == "AAPL"
    assert orders[0]["status"] == "skipped"
    db.close()


def test_gemini_log_roundtrip(tmp_path):
    db = Storage(tmp_path / "t.db")
    run_id = db.start_run(mode="paper", dry_run=True)
    db.log_gemini(run_id, "Compare AAPL vs MSFT", "AAPL has stronger margins...")
    rows = db.recent_gemini()
    assert rows[-1]["prompt"].startswith("Compare")
    assert "margins" in rows[-1]["answer"]
    db.close()
