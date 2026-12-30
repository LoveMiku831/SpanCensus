import io
import json
import tempfile
import unittest
from contextlib import chdir, redirect_stderr, redirect_stdout
from copy import deepcopy
from pathlib import Path

from examples.compare_runs import compare
from examples.compare_runs import main as compare_main
from scripts.showcase import build
from spancensus import LiveTracker, ReplayBudget, audit, load_requests, load_run, plan_replay
from spancensus.__main__ import main
from spancensus.demo import requests


def message(text, key="sensitive"):
    return {"role": "tool", "tool_call_id": key, "content": text}


def row(n, text, cached=None, session="one"):
    usage = {"input_tokens": 100, "output_tokens": 10}
    if cached is not None:
        usage["cached_input_tokens"] = cached
    return {
        "session_id": session,
        "request_id": str(n),
        "messages": [message(text)] if text else [{"role": "user", "content": "test"}],
        "usage": usage,
    }


class PlanTests(unittest.TestCase):
    def test_demo_keeps_first_copy_and_does_not_change_audit(self):
        report = audit(load_requests(requests()))
        before = deepcopy(report)
        p = plan_replay(report, 128)
        self.assertEqual(report, before)
        self.assertEqual(p["tokens_per_copy"], 267)
        self.assertEqual(p["repeat_calls"], 7)
        self.assertEqual((p["fewer_tokens"], p["projected_input"]), (973, 16027))
        self.assertEqual(p["projected_repeats"], 2050)
        self.assertEqual((p["uncached_min"], p["uncached_max"]), (139, 973))
        self.assertEqual(plan_replay(report, 0)["fewer_tokens"], 1869)
        self.assertEqual(plan_replay(report, 999)["fewer_tokens"], 0)
        for bad in (True, -1, 1.5):
            with self.assertRaises(ValueError):
                plan_replay(report, bad)

    def test_changed_returned_and_overlapping_local_ids(self):
        text = "abcd" * 20
        rows = [row(1, "short"), row(2, "short")]
        rows.extend(
            row(i, value, cached, session="two")
            for i, (value, cached) in enumerate(
                [(text, 0), ("change", None), (text, 96), (None, 0), (text, 3), (text, None)]
            )
        )
        p = plan_replay(audit(load_requests(rows)), 10)
        self.assertEqual((p["trace_index"], p["first_call"]), (1, 1))
        self.assertEqual((p["repeat_calls"], p["fewer_tokens"]), (3, 30))
        self.assertEqual((p["uncached_min"], p["uncached_max"]), (7, 24))
        self.assertEqual(p["unknown_cache_calls"], 1)
        self.assertNotIn("sensitive", json.dumps(p))

    def test_refuse_incomplete_inferred_and_missing_evidence(self):
        mixed = [{"type": "text", "text": "data"}, {"type": "image"}]
        with (Path(__file__).parents[1] / "examples" / "codex.jsonl").open(encoding="utf8") as f:
            inferred = audit(load_run(f))
        for report in (
            inferred,
            audit(load_requests([row(1, "abc")])),
            audit(load_requests([row(1, mixed), row(2, mixed)])),
            audit(load_requests([row(1, "x" * 500), row(2, "x" * 500)])),
            audit(load_requests([row(1, "abc"), row(2, "abc", 150)])),
        ):
            self.assertFalse(plan_replay(report)["available"])

    def test_cli_is_opt_in_and_limits_still_use_recorded_counts(self):
        with tempfile.TemporaryDirectory() as td, chdir(td):
            with redirect_stdout(io.StringIO()) as buf:
                self.assertEqual(main(["--demo", "--what-if", "128"]), 0)
            self.assertIn("16,027", buf.getvalue())
            self.assertFalse(list(Path.cwd().iterdir()))
            with redirect_stdout(io.StringIO()) as buf:
                self.assertEqual(main(["--demo", "--json"]), 0)
            original = json.loads(buf.getvalue())
            self.assertNotIn("what_if", original)
            with redirect_stdout(io.StringIO()) as buf:
                self.assertEqual(main(["--demo", "--what-if", "0", "--json"]), 0)
            planned = json.loads(buf.getvalue())
            self.assertEqual(planned.pop("what_if")["fewer_tokens"], 1869)
            self.assertEqual(planned, original)
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(main(["--demo", "--what-if", "0", "--max-replay", "3022"]), 1)


class BudgetTests(unittest.TestCase):
    def test_alert_includes_returned_versions_once_before_usage(self):
        alerts, events = [], []
        budget = ReplayBudget(3, alerts.append)

        def observe(event):
            budget(event)
            events.append(event)

        with LiveTracker(on_event=observe) as tracker:
            for i, value in enumerate(["abcd" * 3, "next", "abcd" * 3, "abcd" * 3, "next"], 1):
                ticket = tracker.request({"messages": [message(value)]})
                self.assertEqual(len(alerts), int(i >= 4))
                tracker.finish(ticket, {"input_tokens": 100, "output_tokens": 5})
        self.assertEqual(alerts, [{"request": 4, "used": 6, "limit": 3, "partial": False}])
        self.assertEqual(budget.used, 7)
        history = audit(load_run(io.StringIO(json.dumps(events))))
        self.assertEqual(history["replay"]["summary"]["repeat_tokens"], budget.used)
        self.assertEqual(plan_replay(history, 1)["fewer_tokens"], 4)
        self.assertNotIn("sensitive", json.dumps(alerts))

    def test_interleaved_conversations_keep_replay_budgets_isolated(self):
        alerts_a, alerts_b = [], []
        budget_a = ReplayBudget(3, alerts_a.append)
        budget_b = ReplayBudget(6, alerts_b.append)
        # Twelve ASCII bytes estimate to three tokens per repeated copy.
        text = "abcdefghijkl"
        body = {"messages": [message(text, key="synthetic-tool")]}
        expected_a = {"request": 3, "used": 6, "limit": 3, "partial": False}
        expected_b = {"request": 4, "used": 9, "limit": 6, "partial": False}

        with LiveTracker(on_event=budget_a) as a, LiveTracker(on_event=budget_b) as b:
            steps = [
                (a, 0, 0),
                (b, 0, 0),
                (a, 3, 0),  # A reaches its limit without alerting.
                (b, 3, 3),
                (a, 6, 3),  # Only A crosses its limit.
                (b, 6, 6),  # B reaches its limit without alerting.
                (b, 6, 9),  # B crosses on its own fourth request.
                (a, 9, 9),
                (b, 9, 12),
            ]
            for tracker, used_a, used_b in steps:
                with self.subTest(used_a=used_a, used_b=used_b):
                    ticket = tracker.request(body)
                    tracker.finish(ticket, {"input_tokens": 100, "output_tokens": 5})
                    self.assertEqual((budget_a.used, budget_b.used), (used_a, used_b))
                    self.assertEqual(budget_a.exceeded, used_a > 3)
                    self.assertEqual(budget_b.exceeded, used_b > 6)
                    self.assertEqual(alerts_a, [expected_a] if used_a > 3 else [])
                    self.assertEqual(alerts_b, [expected_b] if used_b > 6 else [])

        self.assertEqual(alerts_a, [expected_a])
        self.assertEqual(alerts_b, [expected_b])
        self.assertEqual((budget_a.used, budget_b.used), (9, 12))

    def test_partial_and_zero_limit(self):
        budget = ReplayBudget(0)
        with LiveTracker(on_event=budget) as live:
            body = {"messages": [message([{"type": "text", "text": "A"}, {"type": "image"}])]}
            live.request(body)
            self.assertTrue(budget.partial)
            self.assertFalse(budget.exceeded)
            live.request(body)
            self.assertTrue(budget.exceeded)
        with self.assertRaises(ValueError):
            ReplayBudget(-1)


class ComparisonTests(unittest.TestCase):
    def test_same_overall_pass_rate_can_hide_a_regression(self):
        old = [
            {"case": "private-one", "passed": True, "input": 100, "output": 20},
            {"case": "private-two", "passed": False, "input": 120, "output": 10},
        ]
        new = [dict(r, passed=not r["passed"], input=50) for r in reversed(old)]
        pair = compare(old, new)
        self.assertEqual(pair["token_delta"], -120)
        self.assertEqual(pair["baseline"]["pass_rate"], pair["candidate"]["pass_rate"])
        self.assertEqual((pair["regressions"], pair["recoveries"]), (1, 1))
        with tempfile.TemporaryDirectory() as td, chdir(td), redirect_stdout(io.StringIO()) as buf:
            for name, items in [("a", old), ("b", new)]:
                Path(name).write_text("\n".join(map(json.dumps, items)), encoding="utf8")
            self.assertEqual(compare_main(["a", "b"]), 1)
            self.assertEqual(json.loads(buf.getvalue()), pair)
            self.assertNotIn("private-", buf.getvalue())
        for bad in [[], old[:1], old * 2, [dict(old[0], input=-1)], [dict(old[0], passed=0)]]:
            with self.assertRaises(ValueError):
                compare(old, bad)

    def test_public_examples_are_reproducible_and_synthetic_only(self):
        with tempfile.TemporaryDirectory() as td:
            a, b = Path(td) / "one", Path(td) / "two"
            build(a)
            build(b)
            self.assertEqual(
                {p.name for p in a.iterdir()},
                {".nojekyll", "index.html", "loop.html", "baseline.html", "preview.png"},
            )
            for path in a.glob("*.html"):
                self.assertEqual(path.read_bytes(), (b / path.name).read_bytes())
                doc = path.read_text(encoding="utf8")
                self.assertIn('"demo":true', doc)
                self.assertNotIn("parse_field_0", doc)
                self.assertNotIn("missing_css_class", doc)
                self.assertNotIn('type="file"', doc)
                self.assertNotIn(td, doc)
            with self.assertRaises(FileExistsError):
                build(a)
