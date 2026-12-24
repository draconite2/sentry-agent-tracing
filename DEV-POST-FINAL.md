<!-- STATUS 25 Dec 2026: 30/30 envelopes accepted by Sentry. Model was deterministic stub (live providers 403/402); disclosed in post. NOT PUBLISHED, awaiting Yusron review + dashboard screenshots. -->

---
title: "My night-market agent re-read the whole menu every turn — Sentry traces showed me the waste"
published: false
tags: sentrychallenge, python, ai, observability
---

*This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02).*

## What I Built

**Pasar Malam Stall-Keeper** is a small Python agent that takes orders at an
Indonesian night-market (*pasar malam*) food stall. A customer order like
"2x sate sapi, 1x es teh manis" goes through a JSON-action model loop with
four local tools: `get_menu()`, `check_stock(item)`,
`quote_order(items)` (10% promo at Rp100,000+), and `place_order(items)`.

For the measured runs below I used a deterministic stub model behind the
same OpenAI-compatible client interface, driven by a hand-written loop —
no agent framework — so every span in the trace is one I created on
purpose, and the v1/v2 comparison is exactly reproducible. Token counts
are chars/4 estimates from that stub, not billed model usage; the traces
themselves are real and landed in Sentry (30/30 envelopes accepted).

I deliberately shipped a naive **v1** first, because it contains two bugs
I keep seeing in real agents, then fixed both in **v2** and measured the
difference with the same orders:

| | v1 (naive) | v2 (fixed) |
|---|---|---|
| Menu | `get_menu()` returns the full catalog with long descriptions, re-called before every step | Name+price summary cached in the system prompt once; `get_menu()` returns the summary only |
| Item lookup | Exact full-name match: "sate sapi" fails against "Sate Sapi Premium" | Fuzzy match; a miss suggests the closest catalog name |
| Retries | Retry blindly until it works | At most one retry, using the suggested name |

## Demo

- Code: public repo package prepared (`sentry-agent-tracing-publish.tar.gz`), URL to fill after publish approval
- Working demo: `assets/demo-preview.mp4` (11s) plus the live Sentry traces

## How I Traced My Agent with Sentry

Manual instrumentation with the Python SDK (`sentry-sdk` 3.1.0), following
the `gen_ai` span conventions — safer with a custom OpenAI-compatible base
URL, and no double spans from an automatic integration. One order is one
trace:

```
invoke_agent Pasar Malam Stall-Keeper   gen_ai.invoke_agent
├── chat stub-fake-model       gen_ai.chat        input/output tokens
├── execute_tool check_stock            gen_ai.execute_tool  arguments, result, status
├── chat stub-fake-model       gen_ai.chat
├── execute_tool quote_order            gen_ai.execute_tool
└── ...
```

Details that mattered:

- `chat` spans carry `gen_ai.usage.input_tokens` / `output_tokens` /
  `total_tokens` taken from the model response `usage` field, plus input
  and output messages.
- `execute_tool` spans carry tool arguments and results; a failed tool
  call gets error status and `error.type`.
- One `gen_ai.conversation.id` per customer order, set with
  `sentry_sdk.ai.set_conversation_id()`, so the Conversations view groups
  one order's turns.
- In SDK 3.x there is no `start_transaction`: the root `start_span` with
  `sentry.op="gen_ai.invoke_agent"` becomes the segment. Each run starts
  with `sentry_sdk.new_trace()` — without it, a 30-run comparison in one
  process lands as segments of a single trace — and the CLI ends with
  `sentry_sdk.flush()`, without which a short process can exit before the
  spans leave.
- The DSN is read only from the `SENTRY_DSN` environment variable. It is
  never hard-coded, printed, or committed; with no DSN the agent still
  runs and records spans locally.

![Live results chart](assets/live-results-chart.png)

_Dashboard screenshot still to capture before publishing._

## What the Traces Showed

### What went wrong in v1

1. **Wasted tokens.** `get_menu()` returned the full catalog with long
   descriptions, and the agent re-called it before every step, so the
   whole catalog re-entered the context on every turn. In the trace this
   is impossible to miss: repeated `execute_tool get_menu` spans, each
   followed by a `chat` span whose input-token count jumps by roughly the
   size of the catalog.
2. **Broken tool calls.** Item lookup used exact full-name matching, so a
   customer saying "sate sapi" failed against the catalog name
   "Sate Sapi Premium". The trace shows the failed `check_stock` span
   (error status, `error.type=ToolError`) and the agent retrying the same
   failing call instead of adapting.

![v1 trace preview](assets/trace-v1-preview.png)

Across 15 v1 runs the agent averaged 16.6 model calls and 7.2 tool errors per order, and only 3 of 15 orders were placed. Estimated input tokens averaged 68,801 per order, driven by the repeated full-catalog `get_menu` results re-entering context.

### The fix in v2

1. The name+price menu summary is cached in the system prompt once;
   `get_menu()` returns the summary only, and the agent is told not to
   call it unless the customer asks for descriptions.
2. Item lookup is fuzzy (normalised substring / token overlap / difflib),
   a miss suggests the closest catalog name, and the agent retries at
   most once using that suggestion.

![v2 trace preview](assets/trace-v2-preview.png)

### Before / after, measured

Same 5 orders × 3 repeats, both versions, deterministic stub model, traces in Sentry (30/30 envelopes accepted 25 Dec 2026):

| metric (avg per order) | v1 naive | v2 fixed |
|---|---|---|
| orders placed (of 15) | 3 | 15 |
| input tokens | 68,801 | 2,038 |
| output tokens | 183 | 104 |
| model calls | 16.6 | 5.0 |
| tool calls | 15.6 | 4.0 |
| tool errors | 7.2 | 0.0 |
| latency | 6.9 ms | 3.0 ms |

v2 placed every order (15/15 vs 3/15), cut estimated total tokens per order by about 97%, and eliminated tool errors. The honest caveat: these are stub-model estimates, so the percentages show the shape and direction of the waste, not a billed saving. Next I would rerun against a live model and add a span for promo-quote correctness.

## Bonus: Conversations, Broken Tool Calls, Wasted Tokens

All three showed up in one small agent: Conversations grouped each
customer order's turns under one ID, the v1 `check_stock` failures were
broken tool calls caused by exact-name matching, and the repeated
full-catalog `get_menu` calls were wasted input tokens on every turn.
Conversations grouped each order under one ID, the failed `check_stock` spans were the broken tool calls, and repeated `get_menu` spans were the wasted tokens.

## What I Learned

The `gen_ai.usage.input_tokens` attribute on each `chat` span made the waste impossible to argue with: v1's input count jumped after every `get_menu`. Starting each run with `new_trace()` and flushing at exit were the two SDK details that mattered most in a short-lived CLI.

---

<!--
CHECKLIST BEFORE PUBLISHING (delete before publish):
[ ] DSN captured via Secure Vault/env only (never in chat/repo/screenshot)
[ ] pip install -r requirements.txt in the run environment (sentry-sdk 3.x)
[x] Smoke envelope accepted by Sentry (200); dashboard visibility to confirm in screenshot
[x] Scenarios: 5x3x v1/v2, 30/30 envelopes accepted, numbers copied above (stub disclosed)
[ ] Screenshots: Agents/trace list, v1 trace, v2 trace (no DSN/keys visible)
[ ] Public GitHub repo pushed (secret-scan clean), URL filled in Demo
[ ] Every [LIVE: ...] filled or removed; this checklist + header deleted
[ ] Publish on DEV with #sentrychallenge before 28 Dec 2026 14:59 WIB
-->
