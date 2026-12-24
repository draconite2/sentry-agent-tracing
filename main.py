#!/usr/bin/env python3
"""CLI for the Pasar Malam Stall-Keeper agent.

Offline (default, stub model, no network, no credentials):
    python3 main.py --version v1 --order "2x sate sapi, 1x es teh manis"
    python3 main.py --scenarios

Live (real model via 100milionseek + traces to Sentry):
    SENTRY_DSN=... LLM_BASE_URL=... LLM_API_KEY=... \
        python3 main.py --live --scenarios
Secrets are read from the environment only and never printed.
"""

from __future__ import annotations

import argparse
import sys

from stall_keeper.agent import StallKeeperAgent
from stall_keeper.model import FakeModel, OpenAICompatibleModel
from stall_keeper.scenarios import format_summary, run_scenarios
from stall_keeper.tracing import Tracer, flush_sentry, init_sentry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", choices=("v1", "v2"), default="v2")
    parser.add_argument("--order", default="2x sate sapi, 1x es teh manis")
    parser.add_argument("--scenarios", action="store_true",
                        help="run the 5 orders x 3 repeats x v1/v2 comparison")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--live", action="store_true",
                        help="use the real model (LLM_* env) instead of the stub")
    args = parser.parse_args(argv)

    sentry_status = init_sentry()
    sentry_enabled = sentry_status.startswith("enabled")
    print(f"Sentry tracing: {sentry_status}")
    print(f"Model: {'live (100milionseek)' if args.live else 'STUB (offline fake)'}")

    if args.scenarios:
        factory = (lambda: OpenAICompatibleModel()) if args.live else None
        summary = run_scenarios(repeats=args.repeats, model_factory=factory,
                                sentry_enabled=sentry_enabled)
        print(format_summary(summary, stub=not args.live))
        flush_sentry()
        return 0

    model = OpenAICompatibleModel() if args.live else FakeModel()
    agent = StallKeeperAgent(args.version, model=model,
                             tracer=Tracer(sentry_enabled=sentry_enabled))
    result = agent.run(args.order)
    print(f"[{args.version}] {result.final}")
    print(f"model calls={result.model_calls} tool calls={result.tool_calls} "
          f"tool errors={result.tool_errors} "
          f"tokens in/out/total={result.input_tokens}/"
          f"{result.output_tokens}/{result.total_tokens} "
          f"latency={result.latency_ms:.1f}ms")
    if not args.live:
        print("(stub token estimate, chars/4 — not a real model/Sentry number)")
    flush_sentry()
    return 0


if __name__ == "__main__":
    sys.exit(main())
