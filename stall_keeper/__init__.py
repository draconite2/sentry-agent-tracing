"""Pasar Malam Stall-Keeper: a tiny night-market ordering agent.

Built for the Sentry Agent Tracing Challenge (see ../PLAN.md).
v1 is deliberately naive (full-catalog menu every turn, exact-match item
lookup, blind retries); v2 is the fix (cached summary menu, fuzzy match
with suggestions, at most one retry).  Both emit manual gen_ai spans.
"""

from .agent import RunResult, StallKeeperAgent
from .tools import StallTools, ToolError

__all__ = ["RunResult", "StallKeeperAgent", "StallTools", "ToolError"]
