"""Opik observability integration.

Traces the orchestrator's LLM calls and MCP tool calls so a full design
session can be inspected afterwards: which tools were called, with what
arguments, what came back, and how the model reasoned between steps.

Opik is OPTIONAL. If OPIK_API_KEY is not set, every function here
becomes a no-op and the orchestrator runs normally. Observability should
never be the reason a design session fails.
"""

import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)

_opik_client = None
_enabled = False


def init_opik(api_key: Optional[str], project_name: str = "engine-design-agent") -> bool:
    """Initialise Opik if a key is configured.

    Returns True if tracing is active, False otherwise. Never raises --
    a broken observability backend must not take down the agent.
    """
    global _opik_client, _enabled

    if not api_key or api_key.strip() in ("", "..."):
        logger.info("Opik: no API key configured, tracing disabled.")
        return False

    try:
        import opik

        opik.configure(api_key=api_key, use_local=False)
        _opik_client = opik.Opik(project_name=project_name)
        _enabled = True
        logger.info(f"Opik: tracing to project '{project_name}'.")
        return True
    except Exception as e:
        # Deliberately broad: any failure to reach Opik should degrade to
        # "no tracing", never to "no design session".
        logger.warning(f"Opik: could not initialise ({type(e).__name__}: {e}). "
                       f"Continuing without tracing.")
        _enabled = False
        return False


def is_enabled() -> bool:
    return _enabled


def start_trace(name: str, input_data: dict) -> Any:
    """Begin a trace for one conversational turn."""
    if not _enabled or _opik_client is None:
        return None
    try:
        return _opik_client.trace(name=name, input=input_data)
    except Exception as e:
        logger.warning(f"Opik: start_trace failed ({e}).")
        return None


def log_span(
    trace: Any,
    name: str,
    span_type: str,
    input_data: dict,
    output_data: dict,
) -> None:
    """Log one span (an LLM call or a tool call) inside a trace."""
    if not _enabled or trace is None:
        return
    try:
        span = trace.span(name=name, type=span_type, input=input_data)
        span.end(output=output_data)
        # Force delivery: our spans complete in milliseconds, which trips
        # Opik's batching heuristic and can silently drop them.
        _opik_client.flush()
    except Exception as e:
        logger.warning(f"Opik: log_span failed ({e}).")


def end_trace(trace: Any, output_data: dict) -> None:
    """Close a trace."""
    if not _enabled or trace is None:
        return
    try:
        trace.end(output=output_data)
    except Exception as e:
        logger.warning(f"Opik: end_trace failed ({e}).")


def flush() -> None:
    """Flush buffered traces before exit."""
    if not _enabled or _opik_client is None:
        return
    try:
        _opik_client.flush()
    except Exception as e:
        logger.warning(f"Opik: flush failed ({e}).")
