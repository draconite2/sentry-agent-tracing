"""The Pasar Malam Stall-Keeper agent loop (v1 naive / v2 fixed).

One run = one customer order = one Sentry trace:

    invoke_agent Pasar Malam Stall-Keeper        (gen_ai.invoke_agent)
    +- chat <model>                              (gen_ai.chat, usage tokens)
    +- execute_tool get_menu / check_stock / …   (gen_ai.execute_tool)
    +- chat <model>  …

v1 system prompt tells the model to call ``get_menu`` before every step
(full catalog, every turn) and to keep retrying failed tools.
v2 caches the name+price menu summary in the system prompt once and caps
retries at one, using the tool's suggested name.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from .model import FakeModel, parse_action
from .tools import StallTools, ToolError
from .tracing import AGENT_NAME, Tracer

_BASE_PROMPT = """You are the Pasar Malam Stall-Keeper, serving customers at an
Indonesian night-market food stall. Reply with ONE JSON object per turn, either
{"tool": "<name>", "args": {...}} or {"final": "<message to the customer>"}.
Tools: get_menu(), check_stock(item), quote_order(items=[{item, qty}]),
place_order(items=[{item, qty}]).
For each ordered item: check_stock first, then quote_order, then place_order,
then a final message with the order id and total."""

_V1_EXTRA = """
Always call get_menu before every step so you have the full catalog with
descriptions. If a tool call fails, retry it until it works."""

_V2_EXTRA = """
Menu (cached summary, name: price):
{menu}
Do not call get_menu unless the customer asks for descriptions. If a tool
call fails, retry at most once, using the suggested item name if given."""


@dataclass
class RunResult:
    version: str
    request: str
    final: str
    conversation_id: str
    model_calls: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: float = 0.0
    order: dict[str, Any] | None = None
    spans: list = field(default_factory=list)

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


class StallKeeperAgent:
    def __init__(self, version: str = "v2", model: Any = None,
                 tracer: Tracer | None = None, max_steps: int = 40):
        self.version = version
        self.tools = StallTools(version)
        self.model = model if model is not None else FakeModel()
        self.tracer = tracer if tracer is not None else Tracer()
        self.max_steps = max_steps

    def system_prompt(self) -> str:
        if self.version == "v1":
            return _BASE_PROMPT + _V1_EXTRA
        return _BASE_PROMPT + _V2_EXTRA.format(menu=self.tools.menu_summary_text())

    def run(self, request: str) -> RunResult:
        conversation_id = uuid.uuid4().hex
        result = RunResult(version=self.version, request=request, final="",
                           conversation_id=conversation_id)
        messages = [
            {"role": "system", "content": self.system_prompt()},
            {"role": "user", "content": request},
        ]
        model_name = getattr(self.model, "model", None) or getattr(
            self.model, "name", "unknown")
        start = time.perf_counter()
        self.tracer.start_run(conversation_id)
        provider = getattr(self.model, "provider", "openai-compatible")
        with self.tracer.span(
            f"invoke_agent {AGENT_NAME}", "gen_ai.invoke_agent",
            {"gen_ai.agent.name": AGENT_NAME,
             "gen_ai.provider.name": provider,
             "gen_ai.conversation.id": conversation_id,
             "stall_keeper.version": self.version},
        ) as root:
            for _ in range(self.max_steps):
                with self.tracer.span(
                    f"chat {model_name}", "gen_ai.chat",
                    {"gen_ai.request.model": model_name,
                     "gen_ai.agent.name": AGENT_NAME,
                     "gen_ai.provider.name": provider,
                     "gen_ai.conversation.id": conversation_id,
                     "gen_ai.input.messages": json.dumps(messages)},
                ) as chat_span:
                    response = self.model.complete(messages)
                    chat_span.attributes.update({
                        "gen_ai.response.model": response.model,
                        "gen_ai.usage.input_tokens": response.input_tokens,
                        "gen_ai.usage.output_tokens": response.output_tokens,
                        "gen_ai.usage.total_tokens": response.total_tokens,
                        "gen_ai.output.messages": json.dumps(
                            [{"role": "assistant", "content": response.text}]),
                    })
                result.model_calls += 1
                result.input_tokens += response.input_tokens
                result.output_tokens += response.output_tokens
                messages.append({"role": "assistant", "content": response.text})

                try:
                    action = parse_action(response.text)
                except ValueError as exc:
                    messages.append({"role": "tool", "content": json.dumps(
                        {"tool": "_parse", "ok": False, "error": str(exc),
                         "hint": "Reply with one JSON object only."})})
                    continue
                if "final" in action:
                    result.final = str(action["final"])
                    break

                tool = str(action["tool"])
                args = dict(action.get("args") or {})
                result.tool_calls += 1
                with self.tracer.span(
                    f"execute_tool {tool}", "gen_ai.execute_tool",
                    {"gen_ai.tool.name": tool,
                     "gen_ai.agent.name": AGENT_NAME,
                     "gen_ai.tool.call.arguments": json.dumps(args),
                     "gen_ai.conversation.id": conversation_id},
                ) as tool_span:
                    try:
                        output = self.tools.call(tool, args)
                        event = {"tool": tool, "args": args, "ok": True,
                                 "result": output}
                        tool_span.attributes["gen_ai.tool.call.result"] = \
                            json.dumps(output)[:2000]
                        if tool == "place_order":
                            result.order = output
                    except ToolError as exc:
                        result.tool_errors += 1
                        tool_span.status = "error"
                        tool_span.attributes["error.type"] = "ToolError"
                        event = {"tool": tool, "args": args, "ok": False,
                                 "error": str(exc),
                                 "suggestion": exc.suggestion}
                messages.append({"role": "tool", "content": json.dumps(event)})
            else:
                result.final = "(stopped: max steps reached)"
                root.status = "error"
                root.attributes["error.type"] = "MaxStepsExceeded"
            root.attributes.update({
                "gen_ai.usage.input_tokens": result.input_tokens,
                "gen_ai.usage.output_tokens": result.output_tokens,
                "gen_ai.usage.total_tokens": result.total_tokens,
            })
        result.latency_ms = (time.perf_counter() - start) * 1000
        result.spans = list(self.tracer.spans)
        return result
