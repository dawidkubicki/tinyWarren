"""Command-line entry point.

  tinywarren check            # validate config + connectivity, do nothing
  tinywarren once             # run exactly one iteration
  tinywarren run              # run the scheduled loop
  tinywarren status           # show recent orders / gemini Q&A from the DB

Flags:
  --config PATH   (default: config.yaml)
  --log-level LEVEL
"""

from __future__ import annotations

import argparse
import sys

from tinywarren.config import load_config
from tinywarren.logging_setup import setup_logging


def _banner(cfg) -> None:
    print(f"tinyWarren | mode={'LIVE' if cfg.is_live else 'paper'} "
          f"dry_run={cfg.dry_run} llm={'on' if cfg.llm.enabled else 'off'} "
          f"gemini={'on' if cfg.gemini.enabled else 'off'} "
          f"symbols={','.join(cfg.watchlist)}")


def cmd_check(cfg) -> int:
    _banner(cfg)
    problems = cfg.validate_runtime()
    if problems:
        print("\nConfig problems:")
        for p in problems:
            print(f"  - {p}")
        return 1
    print("\nConfig OK. Checking connectivity...")

    # Ollama
    if cfg.llm.enabled:
        from tinywarren.llm.ollama_client import OllamaClient

        ok = OllamaClient(base_url=cfg.ollama_base_url, model=cfg.llm.model).health()
        print(f"  ollama @ {cfg.ollama_base_url}: {'OK' if ok else 'UNREACHABLE'}")

    # Alpaca
    try:
        from tinywarren.broker import AlpacaBroker

        broker = AlpacaBroker(cfg)
        ps = broker.get_portfolio_state()
        print(f"  alpaca: OK (equity=${ps.equity:,.2f}, cash=${ps.cash:,.2f}, "
              f"positions={len(ps.positions)}, market_open={broker.is_market_open()})")
    except Exception as exc:
        print(f"  alpaca: ERROR ({exc})")
        return 1
    return 0


def cmd_once(cfg) -> int:
    from tinywarren.loop import TradingLoop

    loop = TradingLoop(cfg)
    try:
        report = loop.run_once()
        if report and report.results:
            print(f"\nExecuted {len(report.results)} order(s) (dry_run={report.dry_run}):")
            for r in report.results:
                i = r.instruction
                print(f"  {i.side.value:4} {i.qty:>8} {i.symbol:6} -> {r.status.value}  {i.reason}")
        else:
            print("\nNo trades this iteration.")
    finally:
        loop.shutdown()
    return 0


def cmd_run(cfg) -> int:
    from tinywarren.loop import TradingLoop

    loop = TradingLoop(cfg)
    loop.run_forever()
    return 0


def cmd_status(cfg) -> int:
    from tinywarren.storage import Storage

    db = Storage(cfg.storage.db_path)
    print("Recent orders:")
    for o in db.recent_orders(limit=15):
        print(f"  {o['ts'][:19]}  {o['side']:4} {o['qty']:>8} {o['symbol']:6} "
              f"{o['status']:16} {o.get('reason','')}")
    print("\nRecent Gemini Q&A:")
    for g in db.recent_gemini(limit=3):
        print(f"  {g['ts'][:19]}  Q: {g['prompt'][:80]}")
        print(f"                       A: {g['answer'][:120]}")
    db.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tinywarren", description="LLM-assisted stock trading loop")
    parser.add_argument("command", choices=["check", "once", "run", "status"])
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args(argv)

    setup_logging(args.log_level)
    cfg = load_config(args.config)

    if args.command == "check":
        return cmd_check(cfg)
    if args.command == "once":
        return cmd_once(cfg)
    if args.command == "run":
        return cmd_run(cfg)
    if args.command == "status":
        return cmd_status(cfg)
    return 2


if __name__ == "__main__":
    sys.exit(main())
