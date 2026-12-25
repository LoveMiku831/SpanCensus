import io
import json
import unittest
from pathlib import Path

from spancensus import audit, load_requests, load_run
from spancensus.report import render_html, render_text


def tool(key="hidden-id", text="abcdefghijkl"):
    return {"role": "tool", "tool_call_id": key, "name": "hidden-tool", "content": text}


def request(i, *entries, inp=20, cache=None, session="hidden-session"):
    usage = {"prompt_tokens": inp, "completion_tokens": 5}
    if cache is not None:
        usage["prompt_tokens_details"] = {"cached_tokens": cache}
    return {
        "type": "request",
        "session_id": session,
        "request_id": f"hidden-r{i}",
        "messages": [{"role": "user", "content": "hidden-prompt"}, *entries],
        "usage": usage,
    }


def inspect(*rows):
    return audit(load_requests(rows))["replay"]


def native(rows):
    run = load_run(io.StringIO(json.dumps(rows)))
    return audit(run)["replay"]


def codex_call(i, inp=100):
    return {
        "type": "token_usage_record",
        "payload": {
            "response_id": f"hidden-r{i}",
            "usage": {"input_tokens": inp, "output_tokens": 10},
        },
    }


def result(text="abcdefgh"):
    return {
        "type": "response_item",
        "payload": {
            "type": "custom_tool_call_output",
            "call_id": "t1",
            "output": [{"type": "input_text", "text": text}],
        },
    }


class ReplayTests(unittest.TestCase):
    def test_only_later_inclusions_are_repeats(self):
        rows = (request(i, tool()) for i in range(5))
        report = audit(load_requests(rows))
        data = report["replay"]
        self.assertEqual(report["summary"]["counted"], 125)
        self.assertEqual(report["summary"]["overlap"], 0)
        self.assertEqual(data["mode"], "observed")
        self.assertEqual(data["summary"]["first_tokens"], 3)
        self.assertEqual(data["summary"]["repeat_tokens"], 12)
        self.assertEqual(data["summary"]["repeat_appearances"], 4)

    def test_non_contiguous_and_revised_content(self):
        replay = inspect(
            request(1, tool()),
            request(2),
            request(3, tool(text="abc")),
            request(4, tool()),
            request(5, tool()),
        )
        items = next(iter(replay["traces"].values()))["results"]
        self.assertEqual(items[0]["ranges"], [[1, 1], [4, 5]])
        self.assertEqual(replay["summary"]["revisions"], 1)
        self.assertEqual(replay["summary"]["first_tokens"], 4)
        self.assertEqual(replay["summary"]["repeat_tokens"], 6)

    def test_distinct_tools_and_sessions(self):
        data = inspect(
            request(1, tool("x"), tool("y")),
            request(2, tool("x")),
            request(2, tool("x"), session="s2"),
        )
        self.assertEqual(data["summary"]["first_tokens"], 9)
        self.assertEqual(data["summary"]["repeat_tokens"], 3)

    def test_duplicate_request_is_not_a_repeat(self):
        a = request(1, tool())
        out = inspect(a, a)
        self.assertEqual(out["summary"]["repeat_tokens"], 0)
        with self.assertRaisesRegex(ValueError, "request ID"):
            inspect(a, request(1, tool(text="modified")))
        with self.assertRaisesRegex(ValueError, "multiple results"):
            inspect(request(2, tool(), tool()))

    def test_uncached_bounds_applied_per_request(self):
        cases = [(None, 0, 3), (0, 3, 3), (1, 2, 3), (19, 0, 1), (20, 0, 0)]
        for cache, lower, upper in cases:
            m = inspect(request(1, tool()), request(2, tool(), cache=cache))["summary"]
            self.assertEqual((m["uncached_min"], m["uncached_max"]), (lower, upper))
        m = inspect(request(1, tool()), request(2, tool(), cache=20), request(3, tool(), cache=0))[
            "summary"
        ]
        self.assertEqual((m["uncached_min"], m["uncached_max"]), (3, 3))
        m = inspect(*(request(i, tool("x"), tool("y"), cache=4) for i in (1, 2)))["summary"]
        self.assertEqual((m["uncached_min"], m["uncached_max"]), (2, 6))

    def test_too_large_is_excluded(self):
        m = inspect(request(1, tool(), inp=2), request(2, tool()))["summary"]
        self.assertEqual((m["excluded_calls"], m["repeat_tokens"]), (1, 0))

    def test_partial_blocks_and_utf8(self):
        mixed = [{"type": "image", "data": "hidden-picture"}, {"type": "text", "text": "输入测试"}]
        m = inspect(request(1, tool(text=mixed)), request(2, tool(text=mixed)))["summary"]
        self.assertEqual((m["partial_results"], m["repeat_tokens"]), (2, 3))

    def test_anthropic_request_and_responses_input(self):
        a = {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "x", "content": "abc"}],
        }
        b = {"type": "function_call_output", "call_id": "y", "output": "abcdefgh"}
        rows = [request(i, a, b) for i in (1, 2)]
        for row in rows:
            row["input"] = row.pop("messages")
            row["usage"] = {
                "input_tokens": 1,
                "cache_read_input_tokens": 10,
                "cache_creation_input_tokens": 4,
                "output_tokens": 2,
            }
        r = audit(load_requests(rows))
        self.assertEqual(r["summary"]["input"], 30)
        self.assertEqual(r["replay"]["summary"]["repeat_tokens"], 3)

    def test_privacy_preserved_in_run_json_html_and_terminal(self):
        run = load_requests([request(1, tool()), request(2, tool())])
        data = audit(run)
        text = repr(run) + json.dumps(data) + render_text(data) + render_html(data)
        self.assertNotIn("hidden-", text)
        self.assertNotIn("abcdefghijkl", text)

    def test_codex_compaction_and_shrink(self):
        rows = [
            codex_call(1),
            result(),
            codex_call(2),
            codex_call(3),
            {"type": "compacted", "payload": {}},
            codex_call(4),
        ]
        r = native(rows)
        self.assertEqual(r["mode"], "inferred")
        self.assertEqual((r["summary"]["first_tokens"], r["summary"]["repeat_tokens"]), (2, 2))
        self.assertEqual(
            native([codex_call(1), result(), codex_call(2), codex_call(3, 60)])["summary"][
                "repeat_tokens"
            ],
            0,
        )

    def test_codex_output_before_usage_is_not_in_issuing_call(self):
        before = {
            "type": "response_item",
            "payload": {"type": "custom_tool_call", "call_id": "t1", "name": "private"},
        }
        stream = [before, result(), codex_call(1), codex_call(2), codex_call(3)]
        calls = next(iter(native(stream)["traces"].values()))["requests"]
        self.assertEqual([r["first_tokens"] for r in calls], [0, 2, 0])
        self.assertEqual([r["repeat_tokens"] for r in calls], [0, 0, 2])

    def test_claude_branch_and_compaction_boundaries(self):
        def turn(n, previous):
            return {
                "type": "assistant",
                "uuid": n,
                "parentUuid": previous,
                "message": {"id": n, "usage": {"input_tokens": 10, "output_tokens": 2}},
            }

        start = {
            "type": "user",
            "uuid": "user",
            "message": {
                "content": [{"type": "tool_result", "tool_use_id": "test", "content": "abcdef"}]
            },
        }
        a = turn("1", "user")
        b = turn("2", "1")
        self.assertEqual(native([start, a, b])["summary"]["repeat_tokens"], 2)
        self.assertEqual(native([start, a, turn("3", "elsewhere")])["summary"]["repeat_tokens"], 0)
        self.assertEqual(
            native([start, a, {"type": "system", "subtype": "compact_boundary"}, b])["summary"][
                "repeat_tokens"
            ],
            0,
        )

    def test_baseline_modes_and_delta(self):
        old = load_requests([request(1, tool())])
        new = load_requests([request(1, tool()), request(2, tool())])
        self.assertEqual(audit(new, baseline=old)["replay"]["delta"], 3)
        other = load_run(io.StringIO(json.dumps([codex_call(1)])))
        self.assertNotIn("delta", audit(new, baseline=other)["replay"])

    def test_invalid_request_inputs_rejected(self):
        for row in [
            request(1, tool("")),
            request(1, tool(), cache=-1),
            request(1, {"bad": "key"}),
            {**request(1), "session_id": None},
            {**request(1), "messages": None},
        ]:
            with self.assertRaises(ValueError):
                inspect(row)

    def test_synthetic_matrix_conservation(self):
        with (Path(__file__).resolve().parents[1] / "examples" / "requests.jsonl").open() as f:
            report = audit(load_run(f))
        data = report["replay"]
        metrics = data["summary"]
        self.assertEqual((metrics["repeat_tokens"], metrics["repeat_appearances"]), (3023, 18))
        for trace in data["traces"].values():
            self.assertEqual(
                sum(r["repeat_tokens"] for r in trace["requests"]),
                sum(item["repeat_tokens"] for item in trace["results"]),
            )
            for row in trace["requests"]:
                self.assertLessEqual(row["first_tokens"] + row["repeat_tokens"], row["input"])
                self.assertLessEqual(0, row["uncached_min"])
                self.assertLessEqual(row["uncached_min"], row["uncached_max"])
                self.assertLessEqual(row["uncached_max"], row["repeat_tokens"])
