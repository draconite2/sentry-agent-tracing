"""Sentry instrumentation: manual gen_ai spans, DSN only from the env.

Design constraints (from PLAN.md):
  * No DSN in code, logs, or the repo. ``SENTRY_DSN`` is read from the
    environment and never printed; ``init_sentry()`` only reports whether
    tracing ended up enabled.
  * The app must run fine with no DSN and even with no sentry-sdk
    installed (offline tests use the local span recorder instead).
  * Manual spans follow the gen_ai conventions so they work with a
    custom OpenAI-compatible base URL and don't double up with an
    automatic OpenAI integration:
      root  ``invoke_agent Pasar Malam Stall-Keeper``  op gen_ai.invoke_agent
      chat  ``chat <model>``                           op gen_ai.chat
      tool  ``execute_tool <tool>``                    op gen_ai.execute_tool
    with ``gen_ai.usage.*_tokens``, ``gen_ai.conversation.id``, and
    ``error.type`` + error status on failed tool calls.

Verified against sentry-sdk 3.1.0: ``sentry_sdk.start_span(name,
attributes={...})``, ``span.set_attribute(k, v)``, ``span.status = "error"``,
``data_collection={"gen_ai": {"inputs": True, "outputs": True}}``.
Older SDKs are handled defensively (set_data / set_status fallbacks).
"""

from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator

try:  # optional dependency: absence must never break the agent
    import sentry_sdk
except ImportError:  # pragma: no cover - exercised only without the SDK
    sentry_sdk = None  # type: ignore[assignment]

AGENT_NAME = "Pasar Malam Stall-Keeper"


def init_sentry() -> str:
    """Initialise Sentry from ``SENTRY_DSN`` if present.

    Returns a human-readable status that never contains the DSN itself.
    """
    dsn = os.environ.get("SENTRY_DSN", "").strip()
    if not dsn:
        return "disabled (SENTRY_DSN not set; spans recorded locally only)"
    if sentry_sdk is None:
        return "disabled (SENTRY_DSN set but sentry-sdk is not installed)"
    kwargs: dict[str, Any] = {
        "dsn": dsn,
        "traces_sample_rate": 1.0,
        "data_collection": {"gen_ai": {"inputs": True, "outputs": True}},
    }
    try:
        sentry_sdk.init(**kwargs)
    except TypeError:  # older SDK without data_collection
        kwargs.pop("data_collection")
        sentry_sdk.init(**kwargs)
    return "enabled (traces will be sent to Sentry)"


def flush_sentry(timeout: float = 10.0) -> None:
    """Flush pending spans; without this a short CLI run can exit first."""
    if sentry_sdk is not None:
        try:
            sentry_sdk.flush(timeout=timeout)
        except Exception:
            pass


@dataclass
class SpanRecord:
    """Local copy of a span, kept whether or not Sentry is enabled."""

    name: str
    op: str
    attributes: dict[str, Any] = field(default_factory=dict)
    status: str = "ok"
    duration_ms: float = 0.0


class Tracer:
    """Records spans locally and mirrors them to Sentry when enabled."""

    def __init__(self, sentry_enabled: bool = False):
        self.spans: list[SpanRecord] = []
        self.sentry_enabled = sentry_enabled and sentry_sdk is not None

    def start_run(self, conversation_id: str) -> None:
        """Start a fresh trace + conversation for one agent run.

        Without new_trace() every run in one process (e.g. the 30-run
        scenario comparison) lands as segments of a single trace.
        """
        if not self.sentry_enabled:
            return
        try:
            if hasattr(sentry_sdk, "new_trace"):
                sentry_sdk.new_trace()
        except Exception:
            pass
        try:
            from sentry_sdk import ai as _ai
            _ai.set_conversation_id(conversation_id)
        except Exception:
            pass

    @contextmanager
    def span(self, name: str, op: str,
             attributes: dict[str, Any] | None = None) -> Iterator[SpanRecord]:
        record = SpanRecord(name=name, op=op, attributes=dict(attributes or {}))
        self.spans.append(record)
        start = time.perf_counter()
        sentry_span = None
        cm = None
        if self.sentry_enabled:
            attrs = {"sentry.op": op, "gen_ai.operation.name": op.removeprefix("gen_ai.")}
            attrs.update(_sentry_safe(record.attributes))
            try:
                cm = sentry_sdk.start_span(name=name, attributes=attrs)
                sentry_span = cm.__enter__()
            except Exception:
                cm, sentry_span = None, None  # tracing must never break the agent
        try:
            yield record
        except Exception as exc:
            record.status = "error"
            record.attributes.setdefault("error.type", type(exc).__name__)
            raise
        finally:
            record.duration_ms = (time.perf_counter() - start) * 1000
            if sentry_span is not None:
                try:
                    for key, value in _sentry_safe(record.attributes).items():
                        _set_attr(sentry_span, key, value)
                    if record.status == "error":
                        _set_status_error(sentry_span)
                except Exception:
                    pass
                try:
                    cm.__exit__(None, None, None)
                except Exception:
                    pass


def _sentry_safe(attributes: dict[str, Any]) -> dict[str, Any]:
    """Span attribute values must be primitives; JSON-encode the rest."""
    safe: dict[str, Any] = {}
    for key, value in attributes.items():
        if isinstance(value, (str, int, float, bool)) or value is None:
            safe[key] = value
        else:
            safe[key] = json.dumps(value, ensure_ascii=False, default=str)
    return safe


def _set_attr(span: Any, key: str, value: Any) -> None:
    if hasattr(span, "set_attribute"):  # SDK 3.x
        span.set_attribute(key, value)
    elif hasattr(span, "set_data"):  # SDK 2.x
        span.set_data(key, value)


def _set_status_error(span: Any) -> None:
    try:
        span.status = "error"  # SDK 3.x SpanStatus.ERROR
    except Exception:
        if hasattr(span, "set_status"):  # SDK 2.x
            span.set_status("internal_error")
