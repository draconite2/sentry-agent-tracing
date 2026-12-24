"""Model layer: a real OpenAI-compatible client + an offline stub.

The live path talks to 100milionseek (OpenAI-compatible) with a manual
JSON-action loop, because provider tool-calling is documented but untested
on that connector.  The model must answer with ONE JSON object per turn:

    {"tool": "check_stock", "args": {"item": "sate sapi"}}
    {"final": "Order placed: ..."}

Token usage comes from the response ``usage`` field, exactly as a native
tool-calling integration would report it.

``FakeModel`` is the offline stub used by every test and by the scenario
runner: no network, no credentials.  It is a small deterministic policy
that follows the instructions in the system prompt (v1: re-fetch the menu
before every step and retry failures repeatedly; v2: use the cached menu
summary, retry at most once, use the suggested name).  Its token counts
are a chars/4 estimate over the real prompt text, so the v1-vs-v2
difference (full catalog re-sent every turn) shows up honestly in stub
numbers.  Stub numbers are NOT Sentry numbers; real runs replace them.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

DEFAULT_MODEL = "deepseek-v4.1-flash-free"  # per PLAN.md (100milionseek)


@dataclass
class ModelResponse:
    text: str
    input_tokens: int
    output_tokens: int
    model: str

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


def parse_action(text: str) -> dict[str, Any]:
    """Parse one JSON action, tolerating code fences / surrounding prose."""
    cleaned = re.sub(r"```(?:json)?", "", text).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        raise ValueError(f"no JSON object in model reply: {text[:120]!r}")
    action = json.loads(cleaned[start:end + 1])
    if not isinstance(action, dict) or ("tool" not in action and "final" not in action):
        raise ValueError(f"action needs 'tool' or 'final': {action!r}")
    return action


class OpenAICompatibleModel:
    provider = "100milionseek"
    """Chat-completions client for 100milionseek (stdlib only, no openai pkg).

    Base URL and key come from the environment (``LLM_BASE_URL`` /
    ``LLM_API_KEY`` / ``LLM_MODEL``) and are never printed or logged.
    """

    def __init__(self, base_url: str | None = None, api_key: str | None = None,
                 model: str | None = None,
                 opener: Callable[..., Any] | None = None):
        self.base_url = (base_url or os.environ.get("LLM_BASE_URL", "")).rstrip("/")
        self.api_key = api_key or os.environ.get("LLM_API_KEY", "")
        self.model = model or os.environ.get("LLM_MODEL", DEFAULT_MODEL)
        self._opener = opener or urllib.request.urlopen
        if not self.base_url or not self.api_key:
            raise RuntimeError(
                "LLM_BASE_URL and LLM_API_KEY must be set for live runs "
                "(values come from the 100milionseek connector / Secure "
                "Vault; never paste them into chat, code, or the repo)"
            )

    def complete(self, messages: list[dict[str, str]]) -> ModelResponse:
        payload = json.dumps({
            "model": self.model,
            "messages": messages,
            "temperature": 0,
        }).encode()
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        with self._opener(request, timeout=120) as response:
            data = json.loads(response.read().decode())
        text = data["choices"][0]["message"]["content"]
        usage = data.get("usage") or {}
        return ModelResponse(
            text=text,
            input_tokens=int(usage.get("prompt_tokens", 0)),
            output_tokens=int(usage.get("completion_tokens", 0)),
            model=str(data.get("model", self.model)),
        )


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class FakeModel:
    """Deterministic offline stub. See module docstring: stub numbers only."""

    name = "stub-fake-model"
    provider = "stub"

    def complete(self, messages: list[dict[str, str]]) -> ModelResponse:
        action = self._decide(messages)
        text = json.dumps(action)
        prompt_chars = sum(len(m["content"]) for m in messages)
        return ModelResponse(
            text=text,
            input_tokens=_estimate_tokens("x" * prompt_chars),
            output_tokens=_estimate_tokens(text),
            model=self.name,
        )

    # -- policy ---------------------------------------------------------
    def _decide(self, messages: list[dict[str, str]]) -> dict[str, Any]:
        system = messages[0]["content"] if messages else ""
        refetch_menu = "call get_menu before every step" in system
        max_retries = 1 if "retry at most once" in system else 3

        wanted: list[tuple[int, str]] = []
        tool_events: list[dict[str, Any]] = []
        for msg in messages:
            if msg["role"] == "user":
                wanted = [(int(q), name.strip()) for q, name in
                          re.findall(r"(\d+)\s*x\s*([^,.;]+)", msg["content"])]
            elif msg["role"] == "tool":
                tool_events.append(json.loads(msg["content"]))

        if not wanted:
            return {"final": "Sorry, I could not understand the order."}

        # What is the next real (non-menu) step?
        step = self._next_step(wanted, tool_events, max_retries)
        if step.get("final"):
            return step
        # v1 behaviour: re-fetch the full menu before every step.
        last_tool = tool_events[-1]["tool"] if tool_events else None
        if refetch_menu and last_tool != "get_menu":
            return {"tool": "get_menu", "args": {}}
        return step

    def _next_step(self, wanted, tool_events, max_retries) -> dict[str, Any]:
        checks = [e for e in tool_events if e["tool"] == "check_stock"]
        resolved: list[dict[str, Any]] = []  # items confirmed in stock
        for qty, spoken in wanted:
            attempts = [e for e in checks
                        if _same_item(e["args"].get("item", ""), spoken)
                        or (e.get("ok") and _same_item(e["result"]["item"], spoken))]
            success = next((e for e in attempts if e.get("ok")), None)
            if success:
                resolved.append({"item": success["result"]["item"], "qty": qty})
                continue
            failures = [e for e in attempts if not e.get("ok")]
            suggestion = next(
                (e.get("suggestion") for e in reversed(failures)
                 if e.get("suggestion")), None)
            if suggestion and not any(
                    e["args"].get("item") == suggestion for e in checks):
                # v2: one retry, with the suggested catalog name.
                return {"tool": "check_stock", "args": {"item": suggestion}}
            if len(failures) <= max_retries and not suggestion:
                # v1: blind retry of the same failing name (retry loop).
                return {"tool": "check_stock", "args": {"item": spoken}}
            if not failures:
                return {"tool": "check_stock", "args": {"item": spoken}}
            # Retries exhausted: give up on this item, keep the rest.

        if not resolved:
            return {"final": "Sorry, none of those items could be found."}
        if not any(e["tool"] == "quote_order" and e.get("ok") for e in tool_events):
            return {"tool": "quote_order", "args": {"items": resolved}}
        placed = next((e for e in tool_events
                       if e["tool"] == "place_order" and e.get("ok")), None)
        if not placed:
            return {"tool": "place_order", "args": {"items": resolved}}
        order = placed["result"]
        return {"final": f"Order {order['order_id']} placed. "
                         f"Total Rp{order['total_idr']:,}. Terima kasih!"}


def _same_item(a: str, b: str) -> bool:
    """Loose spoken-name comparison for the stub's bookkeeping."""
    ta = set(re.sub(r"[^a-z0-9 ]", " ", a.lower()).split())
    tb = set(re.sub(r"[^a-z0-9 ]", " ", b.lower()).split())
    return bool(ta and tb and (ta <= tb or tb <= ta))
