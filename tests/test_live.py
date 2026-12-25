import asyncio
import hashlib
import io
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from spancensus import LiveTracker, audit, load_run
from spancensus.report import render_html, render_text

try:
    import httpx
except ImportError:
    httpx = None

SECRET = "never-leak-this-raw-body"
EMPTY = {"messages": [{"role": "user", "content": SECRET}]}
USAGE = {"prompt_tokens": 500, "completion_tokens": 3, "unknown": SECRET}


def body(text=SECRET):
    return {
        "model": SECRET,
        "messages": [
            *EMPTY["messages"],
            {"role": "tool", "tool_call_id": SECRET, "name": SECRET, "content": text},
        ],
    }


def read(events):
    report = audit(load_run(io.StringIO(json.dumps(events)), names=True))
    return report, next(iter(report["replay"]["traces"].values()))


class LiveTests(unittest.TestCase):
    def test_flush_privacy_and_unseen(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "capture.jsonl"
            events = []
            with LiveTracker(path, on_event=events.append) as tracker:
                tracker.produced(SECRET, SECRET)
                tracker.produced("private-unused-id", "unused-body")
                ticket = tracker.request(body())
                opened = path.read_text(encoding="utf8")
                inflight = audit(load_run(io.StringIO(opened)))
                self.assertEqual(inflight["session"]["open_capture"], 1)
                self.assertGreater(inflight["summary"]["review"], 0)
                self.assertEqual(inflight["replay"]["summary"]["first_tokens"], 6)
                tracker.finish(ticket, USAGE)
                self.assertNotIn(SECRET, str(vars(tracker)))
            raw = path.read_text(encoding="utf8")
            self.assertEqual(list(map(json.loads, raw.splitlines())), events)
            report, h = read(events)
            self.assertEqual(h["lifecycle"]["unseen"], 1)
            self.assertIsNone(h["lifecycle"]["versions"][1]["last"])
            self.assertEqual(report["summary"]["counted"], 503)
            for s in (
                SECRET,
                "unused-body",
                "private-unused-id",
                hashlib.sha256(SECRET.encode()).hexdigest(),
            ):
                self.assertNotIn(
                    s, raw + json.dumps(report) + render_text(report) + render_html(report)
                )
            with self.assertRaises(FileExistsError):
                LiveTracker(path)
            with self.assertRaises(ValueError):
                tracker.request(EMPTY)

    def test_versions_disappear_return_and_reverse_usage(self):
        events = []
        with LiveTracker(on_event=events.append) as t:
            t.produced(SECRET, "hidden")
            for b in (body("1234"), body("1234"), EMPTY, body("other"), body("1234")):
                t.request(b)
            for n in range(5, 0, -1):
                t.finish(
                    n, {"input_tokens": 100 * n, "output_tokens": 2, "cache_read_input_tokens": 20}
                )
        report, h = read(events)
        self.assertEqual([q["input"] for q in h["requests"]], [120, 220, 320, 420, 520])
        self.assertEqual(
            [m[0] for e in events for m in e.get("moves", [])],
            ["revised", "first", "repeat", "omitted", "revised", "first", "revised", "returned"],
        )
        self.assertEqual(h["results"][0]["ranges"], [[1, 2], [5, 5]])
        self.assertEqual(h["results"][0]["version"], 2)
        self.assertEqual(h["summary"]["repeat_tokens"], 2)
        self.assertEqual(h["lifecycle"]["pending_usage"], 0)
        self.assertEqual(report["summary"]["review"], 0)

    def test_coverage_and_boundaries(self):
        events = []
        with LiveTracker(on_event=events.append) as t:
            for obj in (
                body([{"type": "text", "text": "a"}, {"type": "image"}]),
                body([{"type": "image"}]),
                {"input": [{"type": "function_call_output", "call_id": SECRET, "output": "ab"}]},
                {
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {
                                    "type": "tool_result",
                                    "tool_use_id": SECRET,
                                    "content": [
                                        {"type": "text", "text": "a"},
                                        {"type": "text", "text": "b"},
                                    ],
                                }
                            ],
                        }
                    ]
                },
            ):
                t.finish(t.request(obj), USAGE)
        _, h = read(events)
        self.assertEqual(len(h["lifecycle"]["versions"]), 4)
        self.assertEqual(h["summary"]["partial_results"], 1)
        self.assertEqual(h["summary"]["unsupported_results"], 1)
        self.assertEqual(h["summary"]["repeat_tokens"], 0)

    def test_reject_partial_inputs_duplicates_and_bad_tickets(self):
        events = []
        with LiveTracker(on_event=events.append) as t:
            for b in (
                {"input": "partial"},
                body() | {"previous_response_id": "p"},
                body() | {"conversation": {}},
                {"messages": body()["messages"] * 2},
                {"messages": []},
                {"input": [], "messages": []},
            ):
                with self.assertRaises(ValueError):
                    t.request(b)
            self.assertEqual(t.request(body()), 1)
            with self.assertRaises(ValueError):
                t.produced(SECRET, "other")
            for k, u in ((True, USAGE), (2, USAGE), (1, {"prompt_tokens": SECRET}), (1, {})):
                with self.assertRaises(ValueError):
                    t.finish(k, u)
            t.finish(1, USAGE)
            with self.assertRaises(ValueError):
                t.finish(1, USAGE)
        for change in ({"seq": 2}, {"items": {}}, {"moves": []}, {"name": SECRET}, {"us": -1}):
            with self.assertRaises(ValueError):
                read([events[0], events[1] | change, *events[2:]])
        with self.assertRaises(ValueError):
            read(events + events)

    def test_concurrent_and_replay_without_tokenizer(self):
        events = []
        with patch("spancensus.live.tokenizer", return_value=lambda text: 2):
            with LiveTracker(on_event=events.append, encoding="o200k_base") as t:
                with ThreadPoolExecutor(4) as pool:
                    list(pool.map(lambda _: t.finish(t.request(body()), USAGE), range(50)))
        with patch("spancensus.replay.tokenizer", side_effect=AssertionError):
            report, h = read(events)
        self.assertEqual(h["summary"]["repeat_tokens"], 98)
        self.assertEqual(report["summary"]["calls"], 50)

    @unittest.skipUnless(httpx, "optional HTTPX")
    def test_httpx_hooks_skip_non_model_never_consume_response(self):
        events = []

        def handler(req):
            if req.method == "POST":
                self.assertEqual(events[-1]["event"], "request")
            return httpx.Response(200, json=USAGE)

        async def run(t):
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(handler),
                event_hooks={"request": [t.async_httpx_request]},
            ) as client:
                await client.get("https://offline.invalid/models")
                resp = await client.post(
                    "https://offline.invalid/v1/responses",
                    json=body(),
                    headers={"Authorization": SECRET},
                )
                t.finish(resp.request.extensions["spancensus"], resp.json())

        with LiveTracker(on_event=events.append) as t:
            asyncio.run(run(t))
            with httpx.Client(
                transport=httpx.MockTransport(handler), event_hooks={"request": [t.httpx_request]}
            ) as client:
                resp = client.post("https://offline.invalid/v1/messages", json=body())
                t.finish(resp.request.extensions["spancensus"], resp.json())
        self.assertNotIn(SECRET, json.dumps(events))
        self.assertEqual(read(events)[1]["summary"]["repeat_tokens"], 6)
