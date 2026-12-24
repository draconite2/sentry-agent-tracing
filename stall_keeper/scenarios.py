"""Same orders through v1 and v2, measuring tokens / tool calls / latency.

Default run is fully offline with the stub model: 5 orders x 3 repeats x
2 versions = 30 runs (per PLAN.md).  Stub numbers demonstrate the shape of
the v1 waste; the numbers that go in the DEV post must come from real
runs whose traces landed in Sentry (``--live`` + ``SENTRY_DSN`` set).
"""

from __future__ import annotations

import statistics
from typing import Any

from .agent import StallKeeperAgent
from .model import FakeModel
from .tracing import Tracer

# Customers speak in short names ("sate sapi"), not catalog names
# ("Sate Sapi Premium") — that mismatch is the v1 broken-tool-call bug.
ORDERS: tuple[str, ...] = (
    "2x sate sapi, 1x es teh manis",
    "1x nasi goreng, 1x es jeruk",
    "3x bakso sapi, 2x kerupuk",
    "1x mie goreng, 1x kopi tubruk",
    "2x ayam bakar, 1x jagung bakar",
)


def run_scenarios(repeats: int = 3, model_factory=None,
                  sentry_enabled: bool = False) -> dict[str, Any]:
    """Run every order ``repeats`` times per version; return aggregates."""
    summary: dict[str, Any] = {}
    for version in ("v1", "v2"):
        runs = []
        for _ in range(repeats):
            for order in ORDERS:
                model = model_factory() if model_factory else FakeModel()
                agent = StallKeeperAgent(
                    version, model=model,
                    tracer=Tracer(sentry_enabled=sentry_enabled))
                runs.append(agent.run(order))
        summary[version] = {
            "runs": len(runs),
            "orders_placed": sum(1 for r in runs if r.order),
            "avg_input_tokens": statistics.mean(r.input_tokens for r in runs),
            "avg_output_tokens": statistics.mean(r.output_tokens for r in runs),
            "avg_total_tokens": statistics.mean(r.total_tokens for r in runs),
            "avg_model_calls": statistics.mean(r.model_calls for r in runs),
            "avg_tool_calls": statistics.mean(r.tool_calls for r in runs),
            "avg_tool_errors": statistics.mean(r.tool_errors for r in runs),
            "avg_latency_ms": statistics.mean(r.latency_ms for r in runs),
        }
    return summary


def format_summary(summary: dict[str, Any], stub: bool = True) -> str:
    label = ("STUB numbers (offline fake model, chars/4 token estimate) — "
             "not real Sentry/model numbers" if stub else
             "LIVE numbers (real model; verify traces in Sentry)")
    lines = [
        f"Scenario results — {label}",
        "",
        "| metric (avg per order) | v1 naive | v2 fixed |",
        "|---|---|---|",
    ]
    rows = [
        ("runs", "runs", "{:.0f}"),
        ("orders placed", "orders_placed", "{:.0f}"),
        ("input tokens", "avg_input_tokens", "{:,.0f}"),
        ("output tokens", "avg_output_tokens", "{:,.0f}"),
        ("total tokens", "avg_total_tokens", "{:,.0f}"),
        ("model calls", "avg_model_calls", "{:.1f}"),
        ("tool calls", "avg_tool_calls", "{:.1f}"),
        ("tool errors", "avg_tool_errors", "{:.1f}"),
        ("latency ms", "avg_latency_ms", "{:.1f}"),
    ]
    for label_row, key, fmt in rows:
        lines.append(
            f"| {label_row} | {fmt.format(summary['v1'][key])} "
            f"| {fmt.format(summary['v2'][key])} |")
    v1, v2 = summary["v1"]["avg_total_tokens"], summary["v2"]["avg_total_tokens"]
    if v1:
        lines += ["", f"v2 uses {(1 - v2 / v1) * 100:.0f}% fewer total tokens "
                      f"per order than v1 ({'stub' if stub else 'live'})."]
    return "\n".join(lines)
