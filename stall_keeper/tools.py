"""Stall tools, in a naive v1 flavour and a fixed v2 flavour.

v1 (designed to be found by the traces):
  * ``get_menu()`` returns the FULL catalog with long descriptions, and
    the v1 agent calls it again before every step -> wasted input tokens.
  * ``check_stock()`` is exact-match only, so a customer saying
    "sate sapi" fails against the catalog name "Sate Sapi Premium"
    -> broken tool call + retry loop.

v2 (the fix):
  * ``get_menu()`` returns a name+price summary (the agent also caches
    that summary in its system prompt once, so it rarely calls the tool).
  * Item lookup is fuzzy (normalised substring / token overlap / difflib)
    and a miss raises an error that suggests the closest catalog name.
"""

from __future__ import annotations

import difflib
import re
from typing import Any

from .catalog import BY_NAME, CATALOG


class ToolError(Exception):
    """A tool call failed in a way the agent can react to."""

    def __init__(self, message: str, suggestion: str | None = None):
        super().__init__(message)
        self.suggestion = suggestion


def _normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", text.lower()).strip()


def fuzzy_match(query: str) -> str | None:
    """Best catalog name for a spoken item name, or None if no good match."""
    q = _normalise(query)
    if not q:
        return None
    q_tokens = set(q.split())
    best_name, best_score = None, 0.0
    for item in CATALOG:
        name = _normalise(item.name)
        if q == name:
            return item.name
        tokens = set(name.split())
        overlap = len(q_tokens & tokens) / max(len(q_tokens), 1)
        # Spoken names are usually a prefix/subset of the catalog name.
        subset_bonus = 0.35 if q_tokens <= tokens else 0.0
        ratio = difflib.SequenceMatcher(None, q, name).ratio()
        score = overlap + subset_bonus + 0.3 * ratio
        if score > best_score:
            best_name, best_score = item.name, score
    return best_name if best_score >= 0.75 else None


def closest_name(query: str) -> str | None:
    matches = difflib.get_close_matches(
        _normalise(query), [_normalise(i.name) for i in CATALOG], n=1, cutoff=0.3
    )
    if not matches:
        return None
    for item in CATALOG:
        if _normalise(item.name) == matches[0]:
            return item.name
    return None


class StallTools:
    """Stateful tools for one stall session (stock + placed orders)."""

    def __init__(self, version: str = "v2"):
        if version not in ("v1", "v2"):
            raise ValueError(f"unknown version: {version!r}")
        self.version = version
        self.stock: dict[str, int] = {i.name: i.stock for i in CATALOG}
        self.orders: list[dict[str, Any]] = []

    # -- lookup ---------------------------------------------------------
    def _resolve(self, item: str) -> str:
        if self.version == "v1":
            # Exact full-name match only (case-insensitive): the v1 bug is
            # that spoken short names like "sate sapi" never match the
            # catalog name "Sate Sapi Premium".
            for name in BY_NAME:
                if item.lower() == name.lower():
                    return name
            raise ToolError(f"item not found: {item!r}")
        matched = fuzzy_match(item)
        if matched:
            return matched
        suggestion = closest_name(item)
        hint = f" Did you mean {suggestion!r}?" if suggestion else ""
        raise ToolError(f"item not found: {item!r}.{hint}", suggestion=suggestion)

    # -- tools ----------------------------------------------------------
    def get_menu(self) -> dict[str, Any]:
        if self.version == "v1":
            return {
                "items": [
                    {
                        "name": i.name,
                        "price_idr": i.price_idr,
                        "stock": self.stock[i.name],
                        "description": i.description,
                    }
                    for i in CATALOG
                ]
            }
        return {
            "items": [
                {"name": i.name, "price_idr": i.price_idr} for i in CATALOG
            ],
            "note": "Summary only; ask about a specific item for details.",
        }

    def menu_summary_text(self) -> str:
        """One-line-per-item summary, cached in the v2 system prompt."""
        return "\n".join(f"- {i.name}: Rp{i.price_idr:,}" for i in CATALOG)

    def check_stock(self, item: str) -> dict[str, Any]:
        name = self._resolve(item)
        return {
            "item": name,
            "price_idr": BY_NAME[name].price_idr,
            "stock": self.stock[name],
            "available": self.stock[name] > 0,
        }

    def quote_order(self, items: list[dict[str, Any]]) -> dict[str, Any]:
        lines, subtotal = [], 0
        for entry in items:
            name = self._resolve(str(entry["item"]))
            qty = int(entry["qty"])
            if qty <= 0:
                raise ToolError(f"qty must be positive for {name!r}")
            line_total = BY_NAME[name].price_idr * qty
            subtotal += line_total
            lines.append(
                {"item": name, "qty": qty,
                 "unit_price_idr": BY_NAME[name].price_idr,
                 "line_total_idr": line_total}
            )
        # Night-market promo: 10% off orders of Rp100.000 or more.
        discount = subtotal // 10 if subtotal >= 100_000 else 0
        return {
            "lines": lines,
            "subtotal_idr": subtotal,
            "discount_idr": discount,
            "total_idr": subtotal - discount,
        }

    def place_order(self, items: list[dict[str, Any]],
                    customer: str = "guest") -> dict[str, Any]:
        quote = self.quote_order(items)
        for line in quote["lines"]:
            if self.stock[line["item"]] < line["qty"]:
                raise ToolError(
                    f"insufficient stock for {line['item']!r}: "
                    f"have {self.stock[line['item']]}, want {line['qty']}"
                )
        for line in quote["lines"]:
            self.stock[line["item"]] -= line["qty"]
        order = {
            "order_id": f"PM-{len(self.orders) + 1:04d}",
            "customer": customer,
            **quote,
        }
        self.orders.append(order)
        return order

    # -- dispatch -------------------------------------------------------
    def call(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        if tool == "get_menu":
            return self.get_menu()
        if tool == "check_stock":
            return self.check_stock(str(args["item"]))
        if tool == "quote_order":
            return self.quote_order(list(args["items"]))
        if tool == "place_order":
            return self.place_order(
                list(args["items"]), str(args.get("customer", "guest"))
            )
        raise ToolError(f"unknown tool: {tool!r}")
