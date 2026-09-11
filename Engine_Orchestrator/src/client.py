"""Interactive multi-server MCP client for conceptual engine design.

Connects to the Engine Sizing Agent and Engine Analysis Agent
simultaneously, exposes their combined tools to a Gemini model, and
drives the design workflow conversationally.

Topology note: this is the MULTI-SERVER CLIENT approach. The client
connects to both servers directly rather than going through a composed
proxy server. FastMCP prefixes tool names as `<server-key>_<tool-name>`
when more than one server is configured, which also makes it obvious in
the transcript which agent performed which step.
"""

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

from fastmcp import Client
from google import genai
from google.genai import types

from .config.settings import settings
from .workflow_prompt import ENGINE_DESIGN_WORKFLOW
from . import observability as obs

logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpx2").setLevel(logging.WARNING)
logging.getLogger("opik").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


# JSON Schema keywords that Gemini's FunctionDeclaration rejects.
# Pydantic emits exclusiveMinimum/exclusiveMaximum for gt=/lt= field
# constraints, which is why our validated schemas trip this.
_UNSUPPORTED_SCHEMA_KEYS = {
    "$schema",
    "additionalProperties",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "const",
    "examples",
    "$defs",
    "discriminator",
}


def _strip_unsupported(node):
    """Recursively remove schema keywords Gemini will not accept.

    The constraints are lost from the schema, but NOT from the system:
    the MCP server still validates every argument against the full
    Pydantic model, so an out-of-range value is still rejected -- just
    at call time rather than being advertised up front.
    """
    if isinstance(node, dict):
        return {
            k: _strip_unsupported(v)
            for k, v in node.items()
            if k not in _UNSUPPORTED_SCHEMA_KEYS
        }
    if isinstance(node, list):
        return [_strip_unsupported(v) for v in node]
    return node


def _mcp_tools_to_gemini(mcp_tools) -> list:
    """Convert MCP tool definitions into Gemini function declarations."""
    declarations = []
    for t in mcp_tools:
        raw = getattr(t, "input_schema", None) or getattr(t, "inputSchema", None) or {}
        schema = _strip_unsupported(dict(raw))
        declarations.append(
            types.FunctionDeclaration(
                name=t.name,
                description=(t.description or "")[:1024],
                parameters=schema or {"type": "object", "properties": {}},
            )
        )
    return [types.Tool(function_declarations=declarations)]


class EngineDesignOrchestrator:
    def __init__(self, config: dict):
        self.config = config
        self.client = Client(config)
        self.genai_client = genai.Client(api_key=settings.google_api_key)
        self.history: list = []
        obs.init_opik(settings.opik_api_key, settings.opik_project_name)

    async def start(self):
        async with self.client:
            mcp_tools = await self.client.list_tools()
            gemini_tools = _mcp_tools_to_gemini(mcp_tools)

            print("=" * 68)
            print("  Conceptual Engine Design Orchestrator")
            print("=" * 68)
            print(f"  Servers : {', '.join(self.config['mcpServers'].keys())}")
            print(f"  Tools   : {len(mcp_tools)}")
            for t in mcp_tools:
                print(f"            - {t.name}")
            print()
            print("  Commands: /workflow  start the guided design workflow")
            print("            /tools     list available tools")
            print("            /quit      exit")
            print("=" * 68)
            print()

            while True:
                try:
                    user_input = input("You: ").strip()
                except (EOFError, KeyboardInterrupt):
                    print("\nExiting.")
                    obs.flush()
                    return

                if not user_input:
                    continue
                if user_input == "/quit":
                    print("Exiting.")
                    obs.flush()
                    return
                if user_input == "/tools":
                    for t in mcp_tools:
                        print(f"  {t.name}")
                    continue
                if user_input == "/workflow":
                    user_input = ENGINE_DESIGN_WORKFLOW
                    print("\n[Loaded the guided design workflow]\n")

                await self._turn(user_input, gemini_tools)

    async def _turn(self, user_input: str, gemini_tools):
        """One conversational turn, looping until the model stops calling tools."""
        self.history.append(
            types.Content(role="user", parts=[types.Part(text=user_input)])
        )
        trace = obs.start_trace("design_turn", {"user_input": user_input[:2000]})

        while True:
            try:
                response = await asyncio.to_thread(
                    self.genai_client.models.generate_content,
                    model=settings.model_id,
                    contents=self.history,
                    config=types.GenerateContentConfig(tools=gemini_tools),
                )
            except Exception as e:
                msg = str(e)
                if "RESOURCE_EXHAUSTED" in msg or "429" in msg:
                    print(
                        "\n[Rate limited] Free tier allows only 5 requests/minute.\n"
                        "  Wait ~60s, then re-send your last message.\n"
                        "  Tool results above were computed fine and are not lost.\n"
                    )
                else:
                    print(f"\n[LLM error] {type(e).__name__}: {e}\n")
                while self.history and self.history[-1].role != "user":
                    self.history.pop()
                if self.history:
                    self.history.pop()
                obs.end_trace(trace, {"status": "error"})
                return
            

            candidate = response.candidates[0]
            self.history.append(candidate.content)

            calls = [
                p.function_call
                for p in (candidate.content.parts or [])
                if getattr(p, "function_call", None)
            ]

            texts = [
                p.text
                for p in (candidate.content.parts or [])
                if getattr(p, "text", None)
            ]
            for t in texts:
                print(f"\n{t}\n")

            if not calls:
                obs.end_trace(trace, {"status": "complete"})
                return

            # Execute every requested tool call, then loop back to the model
            for call in calls:
                print(f"  -> calling {call.name}")
                args = dict(call.args or {})
                try:
                    result = await self.client.call_tool(call.name, args)
                    payload = result.structured_content or {
                        "content": [c.text for c in result.content]
                    }
                    print("     ok")
                except Exception as e:
                    # Surface the failure to the model verbatim rather than
                    # letting it guess -- the workflow prompt instructs it
                    # to stop on tool failure.
                    payload = {"error": f"{type(e).__name__}: {e}"}
                    print(f"     FAILED: {e}")

                obs.log_span(trace, call.name, "tool",
                             {"args": args}, {"result": str(payload)[:4000]})

                self.history.append(
                    types.Content(
                        role="user",
                        parts=[
                            types.Part.from_function_response(
                                name=call.name, response=payload
                            )
                        ],
                    )
                )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config",
        default="configs/servers_config.json",
        help="Path to the MCP servers config JSON",
    )
    args = parser.parse_args()

    config_path = Path(args.config)
    if not config_path.exists():
        print(f"Config not found: {config_path}", file=sys.stderr)
        sys.exit(1)

    with open(config_path) as f:
        config = json.load(f)

    if not settings.google_api_key:
        print(
            "GOOGLE_API_KEY is not set. Add it to .env before running.",
            file=sys.stderr,
        )
        sys.exit(1)

    orchestrator = EngineDesignOrchestrator(config)
    asyncio.run(orchestrator.start())


if __name__ == "__main__":
    main()
