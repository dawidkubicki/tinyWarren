"""tinyWarren: an LLM-assisted, risk-gated stock trading loop.

Layers (see README):
  data        -> Alpaca market data
  broker      -> Alpaca trading / execution
  llm         -> Ollama orchestrator (the "brain", outputs plans not orders)
  gemini      -> optional qualitative insights via the Gemini web UI
  strategy    -> deterministic plan -> concrete, risk-checked orders
  storage     -> SQLite logging of everything for backtests/debugging
  orchestrator-> the main loop wiring it all together
"""

__version__ = "0.1.0"
