import io
import json
import unittest

from spancensus import LiveTracker, audit, load_requests, load_run
from spancensus.report import render_html, render_text

READ = ("Read", {"file_path": "secret-path", "offset": 1}, "private text")
MISS = ("Grep", {"pattern": "secret-query"}, "No matches found")
LIST = ("list_directory", {"path": "here"}, "one.txt")
WRITE = ("Edit", {"path": "secret-path"}, "done")


def exercise(steps):
    events = []
    with LiveTracker(on_event=events.append) as rec:
        for n, step in enumerate(steps):
            if step is None:
                rec.boundary()
                continue
            name, args, result, *extra = step
            rec.produced(str(n), result, name=name, arguments=args, **(extra[0] if extra else {}))
    report = audit(load_run(io.StringIO(json.dumps(events)), names=True))
    d = report["detection"]
    items = next(iter(d["traces"].values()))["findings"]
    return d["summary"], items, events, report


def snapshot(n, messages, scope="s"):
    return dict(
        type="request",
        session_id=scope,
        request_id=str(n),
        messages=messages,
        usage={"input_tokens": 100, "output_tokens": 1},
    )


def chat(k):
    return [
        {
            "role": "assistant",
            "tool_calls": [
                {"id": str(k), "function": {"name": "Read", "arguments": json.dumps(READ[1])}}
            ],
        },
        {"role": "tool", "tool_call_id": str(k), "content": READ[2]},
    ]


class DetectionTests(unittest.TestCase):
    def test_full_arguments_identity_and_unchanged_text(self):
        equivalent = ("Read", '{"offset":1,"file_path":"secret-path"}', READ[2])
        stats, items, events, report = exercise([READ, MISS, equivalent])
        self.assertEqual(stats["repeated_read"], 1)
        self.assertEqual(int(items[-1]["previous"], 16), 2)
        self.assertEqual(int(items[-1]["tool"], 16), 4)
        self.assertEqual(events[-2]["alerts"], ["repeated_read"])
        for token in ("secret-path", "secret-query", "private text", "file_path"):
            self.assertNotIn(token, json.dumps(events) + render_html(report) + render_text(report))
        for mid in (
            ("Read", {"file_path": "other"}, READ[2]),
            ("Read", READ[1] | {"offset": 2}, READ[2]),
            ("Read", READ[1], "updated"),
            ("Read", "malformed", READ[2]),
        ):
            self.assertEqual(exercise([READ, mid])[0]["repeated_read"], 0)

    def test_intervening_operations_and_explicit_boundary(self):
        for middle in (WRITE, ("Agent", {}, "ok"), (*READ, {"is_error": True})):
            counts = exercise([READ, middle, READ])[0]
            self.assertEqual((counts["repeated_read"], counts["revisit"]), (0, 1))
        self.assertEqual(exercise([READ, None, READ])[1], [])
        self.assertEqual(exercise([READ, ("Read", READ[1], "changed"), READ])[1], [])

    def test_explicit_empty_evidence_only(self):
        for text in (
            "[]",
            '{"hits": [], "count": 0}',
            "No files found.",
            "0 matches",
            "No results",
        ):
            self.assertEqual(exercise([("Grep", MISS[1], text)])[0]["empty_search"], 1)
        for value in (
            "",
            " ",
            None,
            "not empty: No results",
            "No matches found\nerror",
            "timeout",
            '{"results":[],"error":"timeout"}',
            '{"results":[],"total":4}',
            [{"type": "image"}, {"type": "text", "text": "No results"}],
        ):
            self.assertEqual(exercise([("Grep", MISS[1], value)])[1], [])
        self.assertEqual(exercise([(*MISS, {"is_error": True})])[0]["error"], 1)
        self.assertEqual(exercise([("Read", READ[1], MISS[2])])[1], [])

    def test_retries_vs_search_streaks(self):
        steps = [("Grep", {"pattern": str(i)}, "No matches found") for i in range(5)]
        stats, items, _, _ = exercise(steps)
        self.assertEqual(
            (stats["empty_search"], stats["repeated_empty_search"], stats["loop"]), (5, 0, 0)
        )
        self.assertEqual([x["length"] for x in items if x["kind"] == "search_streak"], [5])
        stats = exercise([MISS, MISS, ("Grep", MISS[1], "hit"), MISS])[0]
        self.assertEqual((stats["repeated_empty_search"], stats["search_streak"]), (1, 0))

    def test_single_and_multi_tool_loops_emit_once(self):
        for base in (
            [READ],
            [READ, MISS],
            [READ, LIST, MISS],
            [MISS],
            [("Read", {"path": str(i)}, "ok") for i in range(6)],
        ):
            stats, items, events, _ = exercise(base * 5)
            self.assertEqual(stats["loop"], 1)
            self.assertEqual(
                [i["seq"] for i in events if "loop" in i.get("alerts", [])], [3 * len(base)]
            )
            loop = next(f for f in items if f["kind"] == "loop")
            self.assertEqual(
                (loop["period"], loop["cycles"], loop["length"]), (len(base), 5, 5 * len(base))
            )
            self.assertEqual(len(loop["pattern"]), len(base))
        self.assertEqual(exercise([READ] * 3 + [None] + [READ] * 3)[0]["loop"], 2)

    def test_no_loops_across_errors_polls_parallel_calls_or_progress(self):
        for steps in (
            [READ, MISS] * 2,
            [READ, READ, None, READ],
            [READ, READ, WRITE, READ],
            [("wait", {}, "ok")] * 8,
            [(*READ, {"parallel": True})] * 5,
            [("Read", READ[1], str(i)) for i in range(10)],
            [(*MISS, {"is_error": True})] * 3,
        ):
            self.assertEqual(exercise(steps)[0]["loop"], 0)

    def test_wire_and_live_snapshots_only_count_new_invocations(self):
        records = [snapshot(i, chat(0)) for i in range(4)]
        records.extend([snapshot(4, chat(0) + chat(1)), snapshot(5, chat(0) + chat(1) + chat(2))])
        events = []
        with LiveTracker(on_event=events.append) as t:
            for row in records:
                t.finish(t.request(row), row["usage"])
        run = load_requests(records)
        base = load_requests(records[:1])
        for report in (
            audit(run, baseline=base),
            audit(load_run(io.StringIO(json.dumps(events))), baseline=base),
        ):
            d = report["detection"]["summary"]
            self.assertEqual((d["read"], d["repeated_read"], d["loop"]), (3, 2, 1))
            self.assertEqual(report["delta"]["counted"], 505)
            self.assertEqual(report["replay"]["summary"]["repeat_appearances"], 6)
        isolated = load_requests([snapshot(1, chat(1), scope=str(i)) for i in range(3)])
        self.assertEqual(audit(isolated)["detection"]["summary"]["repeated_read"], 0)

    def test_responses_anthropic_and_concurrent_batches(self):
        msgs = []
        for k in "abc":
            msgs.extend(
                [
                    dict(type="function_call", name="Read", arguments=READ[1], call_id=k),
                    dict(type="function_call_output", output=READ[2], call_id=k),
                ]
            )
        d = audit(load_requests([snapshot(1, msgs)]))["detection"]["summary"]
        self.assertEqual((d["parallel"], d["read"], d["loop"]), (3, 3, 0))
        msgs = [
            {
                "role": "assistant",
                "content": [dict(type="tool_use", id="x", name="Grep", input=MISS[1])],
            },
            {
                "role": "user",
                "content": [
                    dict(type="tool_result", tool_use_id="x", content=MISS[2], is_error=True)
                ],
            },
        ]
        self.assertEqual(
            audit(load_requests([snapshot(1, msgs)]))["detection"]["summary"]["error"], 1
        )

    def test_native_derived_from_invocation_order(self):
        rows = []
        for n in "abc":
            rows.extend(
                [
                    {
                        "type": "response_item",
                        "payload": {
                            "type": "function_call",
                            "call_id": n,
                            "name": "read_file",
                            "arguments": json.dumps(READ[1]),
                        },
                    },
                    {
                        "type": "token_usage_record",
                        "payload": {
                            "response_id": n,
                            "usage": {"input_tokens": 100, "output_tokens": 1},
                        },
                    },
                    {
                        "type": "response_item",
                        "payload": {
                            "type": "function_call_output",
                            "call_id": n,
                            "output": READ[2],
                        },
                    },
                ]
            )

        def counts(items):
            return audit(load_run(io.StringIO(json.dumps(items))))["detection"]["summary"]

        self.assertEqual(counts(rows)["loop"], 1)
        self.assertEqual(
            counts(rows[:6] + [{"type": "compacted", "payload": {}}] + rows[6:])["loop"], 0
        )
        self.assertEqual(
            counts(
                rows[:6] + [{"type": "event_msg", "payload": {"type": "task_complete"}}] + rows[6:]
            )["loop"],
            0,
        )
        claude = []
        for n in "abc":
            claude.extend(
                [
                    {
                        "type": "assistant",
                        "message": {
                            "id": n,
                            "content": [dict(type="tool_use", id=n, name="Grep", input=MISS[1])],
                        },
                    },
                    {
                        "type": "user",
                        "message": {
                            "content": [dict(type="tool_result", tool_use_id=n, content=MISS[2])]
                        },
                    },
                ]
            )
        self.assertEqual(counts(claude)["repeated_empty_search"], 2)
        self.assertEqual(
            counts(
                claude[:4] + [{"type": "user", "message": {"content": "new task"}}] + claude[4:]
            )["loop"],
            0,
        )

    def test_literal_wrapped_command_requires_full_evidence(self):
        cmd = 'text(await tools.exec_command({cmd:"Get-Content file"}))'

        def wrapped(text, code=0):
            return [
                {
                    "type": "input_text",
                    "text": "Script completed\nWall time 0.7 seconds\nOutput:\n",
                },
                {"type": "input_text", "text": json.dumps(dict(exit_code=code, output=text))},
            ]

        step = ("exec", cmd, wrapped("private text"))
        self.assertEqual(exercise([step] * 3)[0]["loop"], 1)
        for s in (
            ("exec", cmd, wrapped("failed", 1)),
            ("exec", cmd + "; extra()", wrapped("text")),
            ("exec", cmd, "missing exit"),
            ("Bash", {"command": "cat x; cat y"}, "text"),
        ):
            self.assertEqual(exercise([s] * 3)[0]["loop"], 0)

    def test_legacy_capture_and_tamper_rejection(self):
        _, _, events, _ = exercise([READ] * 3)
        events[1]["alerts"] = ["private"]
        with self.assertRaises(ValueError):
            load_run(io.StringIO(json.dumps(events)))
        events[1]["signal"]["kind"] = "private"
        with self.assertRaises(ValueError):
            load_run(io.StringIO(json.dumps(events)))
        events[0]["schema"] = 1
        for e in events[1:-1]:
            del e["signal"], e["alerts"]
        self.assertNotIn("detection", audit(load_run(io.StringIO(json.dumps(events)))))
