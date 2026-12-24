#!/usr/bin/env python3
"""Send classic transaction envelopes (legacy Traces UI) via surrogate.

SDK 3.1 only streams span-v2 items, which the classic Traces dashboard
does not list. This rebuilds each agent run as a `transaction` envelope
item (root segment + child spans) from the local SpanRecords and POSTs
it with ?sentry_key=<surrogate>. No key/DSN in env or file.
"""
import json, sys, time, uuid
from pathlib import Path
sys.path.insert(0, "/opt/muse/skills/custom-connector-setup/bin")
sys.path.insert(0, str(Path.home() / "workspace/sentry-agent-tracing"))
sys.path.insert(0, str(Path(__file__).parent))
from run_live_surrogate import post_envelope, INGEST_HOST, PROJECT_ID
from stall_keeper.agent import StallKeeperAgent
from stall_keeper.model import FakeModel
from stall_keeper.tracing import Tracer

def send(version):
    tracer = Tracer(sentry_enabled=False)
    agent = StallKeeperAgent(version, model=FakeModel(), tracer=tracer)
    t0 = time.time()
    result = agent.run("2x sate sapi, 1x es teh manis")
    t1 = time.time()
    # stretch stub timings to >=1ms/span so waterfall is visible
    records = tracer.spans
    root = records[0]
    trace_id = uuid.uuid4().hex
    ids = [uuid.uuid4().hex[:16] for _ in records]
    cursor = t0
    spans = []
    for rec, sid in zip(records[1:], ids[1:]):
        dur = max(rec.duration_ms, 1.0) / 1000.0
        spans.append({
            "span_id": sid, "parent_span_id": ids[0], "trace_id": trace_id,
            "op": rec.op, "description": rec.name,
            "start_timestamp": cursor, "timestamp": cursor + dur,
            "status": "ok" if rec.status == "ok" else "internal_error",
            "data": {k: (v if isinstance(v,(str,int,float,bool)) else json.dumps(v,default=str))
                     for k, v in rec.attributes.items()},
        })
        cursor += dur
    end = max(t1, cursor)
    payload = {
        "event_id": uuid.uuid4().hex, "type": "transaction",
        "transaction": root.name,
        "transaction_info": {"source": "custom"},
        "start_timestamp": t0, "timestamp": end,
        "environment": "production", "platform": "python",
        "contexts": {"trace": {"trace_id": trace_id, "span_id": ids[0],
                               "op": root.op, "status": "ok",
                               "data": {"stall_keeper.version": version}}},
        "spans": spans,
        "tags": {"stall_keeper.version": version, "model": "stub-fake-model"},
        "sdk": {"name": "sentry.python", "version": "3.1.0"},
    }
    body = json.dumps(payload).encode()
    header = {"event_id": payload["event_id"],
              "sent_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "trace": {"trace_id": trace_id, "environment": "production",
                        "transaction": root.name, "sampled": "true"}}
    item = {"type": "transaction", "content_type": "application/json",
            "length": len(body)}
    envelope = (json.dumps(header).encode() + b"\n" +
                json.dumps(item).encode() + b"\n" + body + b"\n")
    res = post_envelope(envelope)
    print(version, "trace_id", trace_id, "spans", len(spans),
          "orders", result.orders_placed if hasattr(result,'orders_placed') else '?', res)
    return trace_id, res

if __name__ == "__main__":
    for v in ("v1", "v2"):
        send(v)
