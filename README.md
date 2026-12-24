# Pasar Malam Stall-Keeper — Sentry Agent Tracing

A tiny Python agent that takes night-market (pasar malam) food orders
through local tool calls, instrumented with manual Sentry `gen_ai` spans.
Built for the Sentry Agent Tracing Challenge on DEV
(publish deadline **28 Dec 2026, 14:59 WIB**; see `PLAN.md`).

The point of the project is the before/after story the traces tell:

| | v1 (naive) | v2 (fixed) |
|---|---|---|
| Menu | `get_menu()` returns the **full catalog with long descriptions**, and the agent re-calls it **before every step** → the catalog re-enters the context every turn (wasted tokens) | Name+price **summary cached in the system prompt once**; `get_menu()` returns the summary only |
| Item lookup | **Exact full-name match**: a customer saying "sate sapi" fails against catalog name "Sate Sapi Premium" → broken tool call + blind retry loop | **Fuzzy match** (normalised substring / token overlap / difflib); a miss suggests the closest catalog name |
| Retries | Retry until it works (stub caps at 3 retries) | **At most one retry**, using the suggested name |

Tools: `get_menu()`, `check_stock(item)`, `quote_order(items)`
(10% promo at Rp100.000+), `place_order(items)`.

## Tracing

Manual spans (safe with a custom OpenAI-compatible base URL, no double
spans from an automatic OpenAI integration):

- root `invoke_agent Pasar Malam Stall-Keeper` — op `gen_ai.invoke_agent`
- `chat <model>` — op `gen_ai.chat`, with `gen_ai.usage.input_tokens` /
  `output_tokens` / `total_tokens` from the model response `usage`,
  plus input/output messages
- `execute_tool <tool>` — op `gen_ai.execute_tool`, with tool arguments
  and result; failures get error status + `error.type`
- `gen_ai.conversation.id` on every span (one conversation per order,
  via `sentry_sdk.ai.set_conversation_id()`)
- each run starts `sentry_sdk.new_trace()` (otherwise a multi-run process
  lands as one trace) and the CLI ends with `sentry_sdk.flush()`

The DSN is read **only** from the `SENTRY_DSN` environment variable and
is never printed, logged, or committed. With no DSN (or no sentry-sdk
installed) the agent still runs and records spans locally.

## Quick start (offline, free, no account)

Requires Python 3.10+. No dependencies for the stub path.

```bash
python3 -m unittest discover -s tests -v   # 21 tests (1 needs sentry-sdk)
python3 main.py --version v1 --order "2x sate sapi, 1x es teh manis"
python3 main.py --version v2 --order "2x sate sapi, 1x es teh manis"
python3 main.py --scenarios               # 5 orders x 3 repeats x v1/v2
```

The offline path uses a deterministic **stub model** (no network, no
credentials). Its token counts are a chars/4 estimate over the real
prompt text, so the v1 waste (full catalog re-sent every turn) shows up
in the comparison — but stub numbers are **not** real model/Sentry
numbers and must not be quoted in the DEV post as such.

Stub scenario result at scaffold time (averages per order, 15 runs each):

| metric | v1 naive | v2 fixed |
|---|---|---|
| orders placed | 3/15 | 15/15 |
| total tokens (stub estimate) | 68,983 | 2,142 |
| model calls | 16.6 | 5.0 |
| tool calls | 15.6 | 4.0 |
| tool errors | 7.2 | 0.0 |

## Live setup (real model + real traces)

1. **Sentry account** — sign up at sentry.io with Google, choose the
   **Developer plan (free)**. Agent Tracing is included in the free plan
   per the challenge FAQ. **STOP if a card or any fee is asked for.**
   Create an organisation and a **Python** project.
2. **DSN** — copy the project DSN into the Secure Vault / environment
   injection as `SENTRY_DSN`. Never paste it into chat, code, logs, or
   this repo.
3. **Install the SDK** (only needed for live tracing):
   `pip install -r requirements.txt`  (sentry-sdk 3.x)
4. **Model** — 100milionseek is OpenAI-compatible; the agent uses a
   manual JSON-action loop (provider tool-calling is documented but
   untested there) and reads token usage from the response `usage`
   field. Set, from the connector/Secure Vault values:
   `LLM_BASE_URL`, `LLM_API_KEY`, and optionally `LLM_MODEL`
   (default `deepseek-v4.1-flash-free`). Never print or commit these.
   No paid APIs and no smol machines credit for this project.
5. **Smoke test one trace**, then check it appears in the Sentry
   dashboard (Agents / Conversations / trace view) before running the
   full comparison:

   ```bash
   SENTRY_DSN=... LLM_BASE_URL=... LLM_API_KEY=... \
       python3 main.py --live --version v2 --order "2x sate sapi, 1x es teh manis"
   SENTRY_DSN=... LLM_BASE_URL=... LLM_API_KEY=... \
       python3 main.py --live --scenarios
   ```

6. **Collect evidence for the post**: dashboard screenshots of a v1
   trace (menu re-fetches, failed `check_stock`, retry loop, token
   usage), a v2 trace, and the before/after numbers from the live
   scenario run (tokens, tool calls, latency). Only numbers from runs
   whose traces actually landed in Sentry go in the post.
7. **Publish** on DEV with the official template, tag
   `#sentrychallenge`, English, before 28 Dec 2026 14:59 WIB, with a
   public GitHub repo as the demo link.

## Layout

```
main.py                  CLI (stub by default, --live for real runs)
stall_keeper/
  catalog.py             12-item menu (long descriptions = v1 token waste)
  tools.py               get_menu/check_stock/quote_order/place_order, v1+v2
  model.py               OpenAI-compatible client + offline FakeModel stub
  agent.py               agent loop, v1/v2 system prompts, span emission
  tracing.py             Sentry init (env DSN only) + local span recorder
  scenarios.py           5 orders x repeats x v1/v2 measurement
tests/test_stall_keeper.py   21 tests (stub + in-memory Sentry envelope)
PLAN.md                  approved plan, schedule, account steps
```
