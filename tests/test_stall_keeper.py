"""Offline tests: stub model only, no network, no credentials, no DSN.

Run:  python3 -m unittest discover -s tests -v
"""

import io
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from stall_keeper.agent import StallKeeperAgent
from stall_keeper.model import FakeModel, OpenAICompatibleModel, parse_action
from stall_keeper.scenarios import ORDERS, run_scenarios
from stall_keeper.tools import StallTools, ToolError, fuzzy_match
from stall_keeper.tracing import Tracer, flush_sentry, init_sentry


class TestToolsV1Naive(unittest.TestCase):
    def test_full_catalog_menu_with_descriptions(self):
        menu = StallTools("v1").get_menu()
        self.assertEqual(len(menu["items"]), 12)
        self.assertTrue(all(len(i["description"]) > 100 for i in menu["items"]))

    def test_exact_match_stock_check(self):
        tools = StallTools("v1")
        self.assertTrue(tools.check_stock("Sate Sapi Premium")["available"])

    def test_spoken_name_fails_exact_match(self):
        # The designed v1 broken tool call.
        with self.assertRaises(ToolError):
            StallTools("v1").check_stock("sate sapi")


class TestToolsV2Fixed(unittest.TestCase):
    def test_summary_menu_is_small(self):
        v1 = json.dumps(StallTools("v1").get_menu())
        v2 = json.dumps(StallTools("v2").get_menu())
        self.assertLess(len(v2) * 3, len(v1))
        self.assertNotIn("description", v2)

    def test_fuzzy_match_spoken_names(self):
        self.assertEqual(fuzzy_match("sate sapi"), "Sate Sapi Premium")
        self.assertEqual(fuzzy_match("nasi goreng"), "Nasi Goreng Spesial")
        self.assertEqual(fuzzy_match("es jeruk"), "Es Jeruk Peras")
        tools = StallTools("v2")
        self.assertEqual(tools.check_stock("sate sapi")["item"],
                         "Sate Sapi Premium")

    def test_unknown_item_suggests_closest(self):
        with self.assertRaises(ToolError) as ctx:
            StallTools("v2").check_stock("sate sapii premiumm")
        self.assertIsNotNone(ctx.exception.suggestion)

    def test_quote_promo_and_place_order_decrements_stock(self):
        tools = StallTools("v2")
        quote = tools.quote_order([{"item": "sate sapi", "qty": 4}])
        self.assertEqual(quote["subtotal_idr"], 140_000)
        self.assertEqual(quote["discount_idr"], 14_000)  # 10% over Rp100k
        self.assertEqual(quote["total_idr"], 126_000)
        before = tools.stock["Sate Sapi Premium"]
        order = tools.place_order([{"item": "sate sapi", "qty": 4}])
        self.assertEqual(order["order_id"], "PM-0001")
        self.assertEqual(tools.stock["Sate Sapi Premium"], before - 4)

    def test_place_order_insufficient_stock(self):
        with self.assertRaises(ToolError):
            StallTools("v2").place_order(
                [{"item": "Martabak Manis Cokelat", "qty": 999}])


class TestAgentStubRuns(unittest.TestCase):
    ORDER = "2x sate sapi, 1x es teh manis"

    def test_v2_places_full_order_without_errors(self):
        result = StallKeeperAgent("v2", model=FakeModel()).run(self.ORDER)
        self.assertIsNotNone(result.order)
        self.assertEqual(result.tool_errors, 0)
        items = {line["item"] for line in result.order["lines"]}
        self.assertEqual(items, {"Sate Sapi Premium", "Es Teh Manis"})

    def test_v1_broken_tool_call_and_retry_loop(self):
        result = StallKeeperAgent("v1", model=FakeModel()).run(self.ORDER)
        # "sate sapi" never resolves in v1: initial try + 3 blind retries.
        self.assertGreaterEqual(result.tool_errors, 4)
        # The exact-match item still goes through; the order is partial.
        self.assertIsNotNone(result.order)
        items = {line["item"] for line in result.order["lines"]}
        self.assertEqual(items, {"Es Teh Manis"})

    def test_v2_uses_far_fewer_tokens_and_tool_calls(self):
        v1 = StallKeeperAgent("v1", model=FakeModel()).run(self.ORDER)
        v2 = StallKeeperAgent("v2", model=FakeModel()).run(self.ORDER)
        self.assertLess(v2.total_tokens, v1.total_tokens // 2)
        self.assertLess(v2.tool_calls, v1.tool_calls)
        self.assertLess(v2.model_calls, v1.model_calls)

    def test_v1_refetches_menu_every_step_v2_never(self):
        v1 = StallKeeperAgent("v1", model=FakeModel()).run(self.ORDER)
        v2 = StallKeeperAgent("v2", model=FakeModel()).run(self.ORDER)
        v1_menus = [s for s in v1.spans if s.name == "execute_tool get_menu"]
        v2_menus = [s for s in v2.spans if s.name == "execute_tool get_menu"]
        self.assertGreaterEqual(len(v1_menus), 3)
        self.assertEqual(len(v2_menus), 0)

    def test_every_scenario_order_places_in_v2(self):
        for order in ORDERS:
            result = StallKeeperAgent("v2", model=FakeModel()).run(order)
            self.assertIsNotNone(result.order, order)
            self.assertEqual(result.tool_errors, 0, order)


class TestTracingSpans(unittest.TestCase):
    def test_span_structure_and_usage_attributes(self):
        tracer = Tracer(sentry_enabled=False)
        result = StallKeeperAgent("v2", model=FakeModel(),
                                  tracer=tracer).run("1x bakso sapi")
        root = result.spans[0]
        self.assertEqual(root.name, "invoke_agent Pasar Malam Stall-Keeper")
        self.assertEqual(root.op, "gen_ai.invoke_agent")
        self.assertEqual(root.attributes["gen_ai.conversation.id"],
                         result.conversation_id)
        chats = [s for s in result.spans if s.op == "gen_ai.chat"]
        self.assertTrue(chats)
        for chat in chats:
            self.assertIn("gen_ai.usage.input_tokens", chat.attributes)
            self.assertIn("gen_ai.usage.output_tokens", chat.attributes)
            self.assertIn("gen_ai.usage.total_tokens", chat.attributes)
        tools = [s for s in result.spans if s.op == "gen_ai.execute_tool"]
        self.assertEqual({s.attributes["gen_ai.tool.name"] for s in tools},
                         {"check_stock", "quote_order", "place_order"})

    def test_failed_tool_span_has_error_status_and_type(self):
        result = StallKeeperAgent("v1", model=FakeModel()).run("1x sate sapi")
        failed = [s for s in result.spans
                  if s.op == "gen_ai.execute_tool" and s.status == "error"]
        self.assertTrue(failed)
        self.assertTrue(all(s.attributes.get("error.type") == "ToolError"
                            for s in failed))

    def test_runs_fine_without_dsn(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            status = init_sentry()
        self.assertIn("disabled", status)
        result = StallKeeperAgent("v2", model=FakeModel()).run("1x es jeruk")
        self.assertIsNotNone(result.order)


class TestModelLayer(unittest.TestCase):
    def test_parse_action_tolerates_fences_and_prose(self):
        action = parse_action('Sure!\n```json\n{"tool": "get_menu", "args": {}}\n```')
        self.assertEqual(action["tool"], "get_menu")
        self.assertEqual(parse_action('{"final": "done"}')["final"], "done")
        with self.assertRaises(ValueError):
            parse_action("no json here")

    def test_live_model_request_shape_and_usage_without_network(self):
        captured = {}

        def fake_opener(request, timeout=None):
            captured["url"] = request.full_url
            captured["payload"] = json.loads(request.data.decode())
            body = json.dumps({
                "model": "deepseek-v4.1-flash-free",
                "choices": [{"message": {"content": '{"final": "ok"}'}}],
                "usage": {"prompt_tokens": 111, "completion_tokens": 7},
            }).encode()
            return io.BytesIO(body)

        model = OpenAICompatibleModel(
            base_url="https://example.invalid/v1", api_key="test-only",
            opener=fake_opener)
        response = model.complete([{"role": "user", "content": "halo"}])
        self.assertEqual(captured["url"],
                         "https://example.invalid/v1/chat/completions")
        self.assertEqual(captured["payload"]["model"],
                         "deepseek-v4.1-flash-free")
        self.assertEqual((response.input_tokens, response.output_tokens),
                         (111, 7))

    def test_live_model_requires_env_without_printing_secrets(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                OpenAICompatibleModel()


class TestScenarios(unittest.TestCase):
    def test_scenario_runner_stub_aggregates(self):
        summary = run_scenarios(repeats=3)
        self.assertEqual(summary["v1"]["runs"], 15)
        self.assertEqual(summary["v2"]["runs"], 15)
        self.assertEqual(summary["v2"]["orders_placed"], 15)
        self.assertEqual(summary["v2"]["avg_tool_errors"], 0)
        self.assertGreater(summary["v1"]["avg_tool_errors"], 0)
        self.assertLess(summary["v2"]["avg_total_tokens"],
                        summary["v1"]["avg_total_tokens"])


try:
    import sentry_sdk
    from sentry_sdk.transport import Transport as _SentryTransport
except ImportError:  # SDK is optional offline
    sentry_sdk = None


@unittest.skipUnless(sentry_sdk is not None, "sentry-sdk not installed")
class TestSentryEnvelopeLocal(unittest.TestCase):
    """Real SDK, in-memory transport: no network, no real DSN."""

    def test_spans_serialise_and_each_run_is_its_own_trace(self):
        captured = []

        class CaptureTransport(_SentryTransport):
            def capture_envelope(self, envelope):
                for item in envelope.items:
                    if item.type == "span":
                        captured.extend(
                            json.loads(item.payload.get_bytes())["items"])

        sentry_sdk.init(
            dsn="https://public@example.com/1", traces_sample_rate=1.0,
            transport=CaptureTransport(),
            data_collection={"gen_ai": {"inputs": True, "outputs": True}})
        for _ in range(2):
            result = StallKeeperAgent(
                "v2", model=FakeModel(),
                tracer=Tracer(sentry_enabled=True)).run(
                    "2x sate sapi, 1x es teh manis")
            self.assertIsNotNone(result.order)
        flush_sentry()
        ops = {sp["attributes"]["sentry.op"]["value"] for sp in captured}
        self.assertTrue({"gen_ai.invoke_agent", "gen_ai.chat",
                         "gen_ai.execute_tool"} <= ops)
        self.assertEqual(len({sp["trace_id"] for sp in captured}), 2)
        chat = [sp for sp in captured
                if sp["attributes"]["sentry.op"]["value"] == "gen_ai.chat"]
        self.assertTrue(all(
            "gen_ai.usage.input_tokens" in sp["attributes"] for sp in chat))


if __name__ == "__main__":
    unittest.main()
