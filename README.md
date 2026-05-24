# tinyWarren

An LLM-assisted, risk-gated **stock** trading loop.

```
Alpaca data ─┐
             ├─► LLM brain (Ollama) ─► [optional] Gemini research ─► refined plan
Portfolio ───┘                                                          │
                                                                        ▼
                                            deterministic strategy & risk  ─► Alpaca execution
                                                                        │
                                                              SQLite: log everything
```

The local LLM is the **brain** — it decides *when* to research and *what
direction* to lean, but it never picks share counts or sends orders. A
deterministic, fully testable **strategy & risk** module is the only thing that
sizes positions and the only thing that can place trades. Everything is logged
to SQLite for backtesting and debugging.

> **Scope:** US equities via Alpaca only. No crypto.

## Components

| Layer | Module | Responsibility |
|-------|--------|----------------|
| Market data | `tinywarren/data/alpaca_data.py` | Bars, quotes, derived indicators → `MarketSnapshot` |
| Brain | `tinywarren/llm/` | Ollama; emits strict-JSON `LLMDecision` / `RefinedPlan` |
| Research | `tinywarren/gemini/` | Optional Gemini web UI via Playwright (`ask()`) |
| Strategy & risk | `tinywarren/strategy/risk.py` | Plan → concrete, risk-checked orders (deterministic) |
| Execution | `tinywarren/broker/` | Alpaca Trading API; paper/live + dry-run gating |
| Storage | `tinywarren/storage/db.py` | SQLite log of snapshots, plans, Q&A, orders |
| Orchestrator | `tinywarren/loop.py` | The scheduled loop wiring it all together |

## Safety model

Three independent guards before a real order is sent:

1. **`dry_run: true`** (default) — orders are computed and logged but never submitted.
2. **`mode: paper`** (default) — uses Alpaca's paper endpoint.
3. **Live gate** — `mode: live` is honored *only* if env `TINYWARREN_ALLOW_LIVE=yes`
   is also set. Otherwise the run refuses to start.

The LLM cannot bypass any of these: it only produces a high-level plan, and all
sizing/exposure/stop-loss limits live in the deterministic strategy.

## Setup

```bash
python3 -m venv venv && source venv/bin/activate     # one already exists here
pip install -e .                                     # or: pip install -r requirements.txt

cp .env.example .env            # add your Alpaca paper keys
cp config.example.yaml config.yaml

# Local LLM (on the RTX 3080 box):
#   install Ollama, then:  ollama pull llama3.1

# Optional research via Gemini web UI:
pip install playwright && playwright install chromium
# then set gemini.enabled: true in config.yaml (first run must be headed to log in)
```

## Usage

```bash
tinywarren check     # validate config + Alpaca/Ollama connectivity, trade nothing
tinywarren once      # run a single iteration (great with dry_run: true)
tinywarren run       # run the scheduled loop
tinywarren status    # show recent orders + Gemini Q&A from the DB
```

(`python -m tinywarren.cli <cmd>` works too if you didn't `pip install -e .`.)

## Recommended first run

1. `dry_run: true`, `mode: paper`, `gemini.enabled: false`.
2. `tinywarren check` → confirm Alpaca + Ollama are reachable.
3. `tinywarren once` → inspect the proposed (but un-sent) orders.
4. Flip `dry_run: false` (still paper) to actually trade the paper account.
5. Only after extended paper validation consider live — and even then it needs
   the explicit env gate.

## Tests

```bash
pytest
```

The deterministic strategy, indicators, storage, and the safety gate are unit
tested. The Alpaca/Ollama/Gemini integrations are thin adapters exercised via
`tinywarren check` / `tinywarren once` against your real accounts.

## Deployment (RTX 3080 box)

- `deploy/tinywarren.service` — a systemd unit running `tinywarren run`.
- `deploy/Dockerfile` — containerized runtime (mount `.env` + `config.yaml`).

## Gemini caveat

Automating the Gemini **web UI** can violate Google's Terms of Service and
breaks whenever they change their markup. It's off by default and isolated in
`tinywarren/gemini/`. For anything serious, prefer the official Gemini API and
implement a new `GeminiClient` subclass — the rest of the system won't change.
