import io
import json
import unittest
from pathlib import Path

from spancensus import audit, load_run

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def read(*rows, names=False):
    data = "\n".join(json.dumps(row) for row in rows)
    return audit(load_run(io.StringIO(data), names=names))


def record(key, inp=100, total=None):
    usage = {"input_tokens": inp, "output_tokens": 10, "cached_input_tokens": 50}
    payload = {"response_id": key, "usage": usage}
    if total:
        payload["thread_token_usage"] = {"input_tokens": total, "output_tokens": total // 10}
    return {"type": "token_usage_record", "payload": payload}


def snapshot(n, usage=True):
    info = {"total_token_usage": {"input_tokens": n * 100, "output_tokens": n * 10}}
    if usage:
        info["last_token_usage"] = {"input_tokens": 100, "output_tokens": 10}
    return {"type": "event_msg", "payload": {"type": "token_count", "info": info}}


def assistant(identity="one", session="private-session", **params):
    return {
        "type": "assistant",
        "sessionId": session,
        "message": {
            "id": identity,
            "model": "private-model",
            "content": [{"type": "text", "text": "private-text"}],
            "usage": {
                "input_tokens": 30,
                "output_tokens": 20,
                "cache_read_input_tokens": 50,
                "cache_creation_input_tokens": 20,
            },
        },
        **params,
    }


class SessionTests(unittest.TestCase):
    def test_reference_fixtures(self):
        for label, calls, tools, counted in [("codex", 6, 3, 11610), ("claude", 4, 1, 2600)]:
            with (EXAMPLES / f"{label}.jsonl").open() as f:
                report = audit(load_run(f))
            self.assertEqual(report["session"]["source"], label)
            self.assertEqual(report["session"]["results"], tools)
            self.assertEqual(report["summary"]["calls"], calls)
            self.assertEqual(report["summary"]["counted"], counted)
            self.assertEqual(report["summary"]["review"], 0)
            self.assertNotIn("demo-chat", json.dumps(report))

    def test_codex_prefers_usage_records_over_snapshots_and_guardian(self):
        guard = {
            "type": "event_msg",
            "payload": {"type": "raw_response_completed", "token_usage": {}},
        }
        report = read(record("r1"), snapshot(1), guard, record("r2"), snapshot(2))
        self.assertEqual(report["summary"]["counted"], 220)
        self.assertEqual(report["summary"]["cache_read"], 100)
        self.assertEqual(report["session"]["ignored_snapshots"], 2)

    def test_legacy_and_repeated_snapshots(self):
        r = read(snapshot(1), snapshot(1), snapshot(2), snapshot(3, False))
        self.assertEqual((r["summary"]["counted"], r["session"]["ignored_snapshots"]), (330, 1))

    def test_inherited_snapshot_is_not_a_new_call(self):
        old = snapshot(7)
        compact = {
            "type": "compacted",
            "payload": {
                "latest_token_usage_record": {
                    "thread_token_usage": old["payload"]["info"]["total_token_usage"]
                }
            },
        }
        self.assertEqual(read(compact, old, snapshot(8))["summary"]["calls"], 1)
        with self.assertRaises(ValueError):
            read(compact, old)

    def test_independent_thread_usage_check_and_missing_record(self):
        good = read(record("a", total=900), record("b", total=1000))
        self.assertEqual(good["summary"]["counted"], 220)
        self.assertEqual(good["summary"]["review"], 0)
        bad = read(record("a", total=900), record("b", total=1100))
        self.assertEqual(bad["summary"]["review"], 1)
        self.assertEqual(bad["traces"][0]["verification"]["input_gap"], 100)

    def test_model_requests_are_not_identified_by_amount(self):
        r = read(record("a"), record("b"), record("a"))
        self.assertEqual(r["summary"]["calls"], 2)
        with self.assertRaisesRegex(ValueError, "conflicting"):
            read(record("a"), record("a", 150))

    def test_claude_stream_fragments_and_independent_totals(self):
        end = {"type": "result", "usage": {"input_tokens": 100, "output_tokens": 40}}
        out = read(assistant(), assistant(), end)
        self.assertEqual(out["summary"]["counted"], 120)
        self.assertEqual(out["session"]["duplicates"], 1)
        self.assertEqual(out["traces"][0]["verification"]["output_gap"], 20)
        self.assertIn("usage_gap", out["traces"][0]["spans"][0]["issues"])

    def test_shared_identity_across_agents_is_separate(self):
        out = read(assistant(), assistant(parent_tool_use_id="worker"), assistant(session="two"))
        self.assertEqual((len(out["traces"]), out["summary"]["calls"]), (3, 3))

    def test_native_privacy(self):
        self.assertNotIn("private-", json.dumps(read(assistant("private-id"))))
        labeled = json.dumps(read(assistant("private-id"), names=True))
        self.assertIn("private-model", labeled)
        for value in ("private-session", "private-id", "private-text"):
            self.assertNotIn(value, labeled)

    def test_unusable_inputs(self):
        for invalid in (
            [],
            [snapshot(1, False)],
            [assistant(), record("a")],
            [record("a", -1)],
            [{"type": "assistant", "message": "private-content"}],
        ):
            with self.assertRaises(ValueError):
                read(*invalid)

    def test_legacy_interleaved_tool_result(self):
        a = {
            "type": "response_item",
            "payload": {"type": "function_call", "call_id": "private-tool", "name": "run"},
        }
        b = {
            "type": "response_item",
            "payload": {
                "type": "function_call_output",
                "call_id": "private-tool",
                "output": "private-text",
            },
        }
        out = read(a, b, snapshot(1), snapshot(2))
        spans = out["traces"][0]["spans"]
        self.assertEqual(spans[2]["parent"], spans[1]["id"])
        self.assertEqual(out["session"]["results"], 1)
        self.assertNotIn("private-", json.dumps(out))
