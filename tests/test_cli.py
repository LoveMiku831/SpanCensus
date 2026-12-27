import io
import json
import os
import stat
import subprocess
import tempfile
import unittest
from contextlib import chdir, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from spancensus.__main__ import main

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
CURRENT = str(EXAMPLES / "agent.jsonl")
BASE = str(EXAMPLES / "baseline.json")


def run(*args, stdin=""):
    out, err = io.StringIO(), io.StringIO()
    with patch("sys.stdin", io.StringIO(stdin)), redirect_stdout(out), redirect_stderr(err):
        try:
            code = main(list(args))
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def record():
    return {
        "traceId": "a" * 32,
        "spanId": "b" * 16,
        "name": "private-name",
        "attributes": {
            "gen_ai.operation.name": "chat",
            "gen_ai.provider.name": "private-provider",
            "gen_ai.response.id": "private-id",
            "gen_ai.input.messages": "private-message",
            "gen_ai.usage.input_tokens": 100,
            "gen_ai.usage.output_tokens": 10,
        },
    }


class CLITests(unittest.TestCase):
    def test_installed_demo_matches_the_documented_fixture(self):
        from spancensus.demo import requests

        fixture = EXAMPLES / "requests.jsonl"
        expected = [json.loads(line) for line in fixture.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(list(requests()), expected)
        with tempfile.TemporaryDirectory() as temp, chdir(temp):
            self.assertEqual(run("--demo", "--json"), run(str(fixture), "--names", "--json"))
            self.assertEqual(list(Path.cwd().iterdir()), [])
            code, out, err = run("--demo")
            self.assertEqual((code, err), (0, ""))
            self.assertIn("3,023", out)
            self.assertIn("spancensus-demo.html", out)
            page = Path("spancensus-demo.html")
            html = page.read_text(encoding="utf-8")
            self.assertIn('"demo":true', html)
            self.assertIn("function drawCard(", html)
            self.assertNotIn("__CARD_JS__", html)
            self.assertNotIn("parse_field_0", html)
            page.write_text("another document", encoding="utf-8")
            self.assertEqual(run("--demo")[0], 2)
            self.assertEqual(page.read_text(encoding="utf-8"), "another document")
            self.assertEqual(run("--demo", "--html", "other.html", "--max-replay", "3022")[0], 1)
            self.assertTrue(Path("other.html").is_file())

    def test_latest_only_reads_the_newest_matching_main_session(self):
        for agent, env, directory, filename, total in (
            ("codex", "CODEX_HOME", "sessions/2026/01/01", "rollout-z.jsonl", 11610),
            ("claude", "CLAUDE_CONFIG_DIR", "projects/one", "z.jsonl", 2600),
        ):
            with (
                self.subTest(agent=agent),
                tempfile.TemporaryDirectory() as temp,
                patch.dict(os.environ, {env: temp}),
            ):
                parent = Path(temp) / directory
                parent.mkdir(parents=True)
                args = ("--latest", agent, "--json")
                code, _, err = run(*args)
                self.assertEqual(code, 2)
                self.assertIn("--demo", err)
                old = parent / filename
                old.write_text("not a transcript", encoding="utf8")
                os.utime(old, (1, 1))
                current = parent / filename.replace("z.", "a.")
                current.write_bytes((EXAMPLES / f"{agent}.jsonl").read_bytes())
                os.utime(current, (2, 2))
                (parent / "agent-worker.jsonl").write_text("ignored", encoding="utf8")
                (parent / "subagents").mkdir()
                (parent / "subagents/worker.jsonl").write_text("ignored", encoding="utf8")
                if os.name != "nt":
                    # Windows often requires extra privileges to create links. Exercise
                    # both kinds of link metadata independently on every platform below.
                    outsider = Path(temp) / "outside.jsonl"
                    outsider.write_text("ignored", encoding="utf8")
                    (parent / filename.replace("z.", "link.")).symlink_to(outsider)
                    (parent / "link-dir").symlink_to(Path(temp), target_is_directory=True)
                code, out, err = run(*args)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(json.loads(out)["summary"]["counted"], total)
                self.assertNotIn(temp, out)
                self.assertEqual(run(*args, "--html", str(current))[0], 2)
                self.assertEqual(current.read_bytes(), (EXAMPLES / f"{agent}.jsonl").read_bytes())
                # Do not silently switch to a different session if the latest log is malformed.
                os.utime(old, (3, 3))
                self.assertEqual(run(*args)[0], 2)

    def test_latest_skips_symlinks_and_windows_junctions(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"CODEX_HOME": temp}):
            root = Path(temp) / "sessions"
            junction = root / "junction"
            junction.mkdir(parents=True)
            (junction / "rollout-external.jsonl").write_text("ignored", encoding="utf8")
            link = root / "rollout-link.jsonl"
            link.write_text("ignored", encoding="utf8")
            original = Path.lstat

            def metadata(path):
                if path == link:
                    return SimpleNamespace(st_mode=stat.S_IFLNK)
                if path == junction:
                    return SimpleNamespace(
                        st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT
                    )
                if path.parent == junction:
                    self.fail("descended into a junction")
                return original(path)

            with patch.object(Path, "lstat", metadata):
                code, out, err = run("--latest", "codex", "--json")
            self.assertEqual((code, out), (2, ""))
            self.assertIn("no codex sessions", err)

    def test_latest_rejects_ties_without_opening_logs_or_exposing_paths(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {"CODEX_HOME": temp}):
            root = Path(temp) / "sessions"
            root.mkdir()
            for name in ("private-a", "private-b"):
                file = root / f"rollout-{name}.jsonl"
                file.write_text("not a transcript", encoding="utf8")
                os.utime(file, (5, 5))
            with patch.object(Path, "open", side_effect=AssertionError("opened ambiguous log")):
                code, out, err = run("--latest", "codex", "--json")
            self.assertEqual((code, out), (2, ""))
            self.assertIn("latest timestamp", err)
            self.assertNotIn(temp, err)
            self.assertNotIn("private-", err)
            with patch.object(Path, "lstat", side_effect=PermissionError("private-location")):
                code, out, err = run("--latest", "codex")
            self.assertEqual((code, out), (2, ""))
            self.assertNotIn("private-location", err)

    def test_only_latest_discovers_sessions(self):
        with patch("spancensus.__main__._latest", side_effect=AssertionError("unexpected scan")):
            self.assertEqual(run("--demo", "--json")[0], 0)
            self.assertEqual(run(CURRENT, "--baseline", BASE)[0], 0)
            self.assertEqual(run("-", stdin=json.dumps(record()))[0], 0)

    @unittest.skipUnless((EXAMPLES.parent / ".git").exists(), "requires a Git checkout")
    def test_private_output_paths_are_ignored(self):
        paths = [
            "local/codex.html",
            "local/claude.html",
            "local/report.html",
            "codex.html",
            "claude.html",
            "spancensus.json",
            "spancensus-summary.png",
        ]
        ignored = subprocess.check_output(
            ["git", "check-ignore", "--no-index", "--", *paths, "spancensus/report.html"],
            cwd=EXAMPLES.parent,
            env=os.environ.copy(),  # Preserve empty Git settings after mocking os.environ on Windows.
            text=True,
        )
        self.assertEqual(ignored.splitlines(), paths)

    def test_source_choices_are_exclusive(self):
        for args in [
            ("--demo", CURRENT),
            ("--demo", "--baseline", BASE),
            ("--demo", "--latest", "codex"),
            ("--demo", "--format", "claude"),
            ("--latest", "codex", "--format", "claude"),
            ("--latest", "claude", CURRENT),
        ]:
            with self.subTest(args=args):
                self.assertEqual(run(*args)[0], 2)

    def test_opt_in_behavior_gates_and_missing_evidence(self):
        from spancensus import LiveTracker

        events = []
        with LiveTracker(on_event=events.append) as live:
            for i in range(3):
                live.produced(str(i), "No files found", name="Glob", arguments={"pattern": "test"})
        data = json.dumps(events)
        self.assertEqual(run("-", stdin=data)[0], 0)
        for rule in ("empty-search", "repeated-empty-search", "search-streak", "loop"):
            code, out, err = run("-", "--fail-on", rule, stdin=data)
            self.assertEqual(code, 1)
            self.assertIn("period 1 x 3 cycles", out)
            self.assertIn("detected", err)
        self.assertIn("requires eligible", run("-", "--fail-on", "repeated-read", stdin=data)[2])
        self.assertEqual(run(CURRENT, "--fail-on", "loop")[0], 1)
        self.assertEqual(
            run("-", "--fail-on", "loop", stdin=json.dumps(events[:3] + [events[-1] | {"seq": 3}]))[
                0
            ],
            0,
        )

    def test_live_capture_requires_end_and_recorded_usage_for_gates(self):
        from spancensus import LiveTracker

        events = []
        with LiveTracker(on_event=events.append) as live:
            body = {"messages": [{"role": "tool", "tool_call_id": "key", "content": "text"}]}
            for _ in range(2):
                live.finish(live.request(body), {"input_tokens": 100, "output_tokens": 1})
        for limit, rows, code in (
            (1, events, 0),
            (0, events, 1),
            (1, events[:-1], 1),
            (1, events[:-2], 1),
        ):
            self.assertEqual(
                run("-", "--format", "live", "--max-replay", str(limit), stdin=json.dumps(rows))[0],
                code,
            )
        self.assertEqual(run("-", "--format", "requests", stdin=json.dumps(events))[0], 2)

    def test_replay_budget_requires_complete_request_text(self):
        sample = str(EXAMPLES / "requests.jsonl")
        self.assertEqual(run(sample, "--max-replay", "3023")[0], 0)
        self.assertEqual(run(sample, "--max-replay", "3022")[0], 1)
        for path in (CURRENT, str(EXAMPLES / "codex.jsonl")):
            self.assertEqual(run(path, "--max-replay", "999999")[0], 1)
        row = {
            "type": "request",
            "session_id": "s",
            "request_id": "one",
            "messages": [{"role": "tool", "tool_call_id": "abc", "content": [{"type": "image"}]}],
            "usage": {"input_tokens": 10, "output_tokens": 2},
        }
        self.assertEqual(run("-", "--max-replay", "100", stdin=json.dumps(row))[0], 1)

    def test_auto_detect_native_session_and_reject_wrong_format(self):
        path = str(EXAMPLES / "claude.jsonl")
        code, out, _ = run(path, "--json", "--strict")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["session"]["duplicates"], 1)
        self.assertEqual(run(path, "--format", "codex")[0], 2)

    def test_stream_gap_blocks_budget(self):
        data = Path(EXAMPLES / "claude.jsonl").read_text(encoding="utf8")
        end = {"type": "result", "usage": {"input_tokens": 2400, "output_tokens": 201}}
        code, out, _ = run("-", "--max-tokens", "9999", stdin=data + "\n" + json.dumps(end))
        self.assertEqual(code, 1)
        self.assertIn("Usage gap", out)

    def test_budgets_are_inclusive_and_independent(self):
        args = (CURRENT, "--baseline", BASE, "--strict")
        for option, limit in [
            ("--max-tokens", 6600),
            ("--max-growth", 600),
            ("--max-overlap", 14700),
        ]:
            with self.subTest(option):
                self.assertEqual(run(*args, option, str(limit))[0], 0)
                code, out, err = run(*args, option, str(limit - 1), "--json")
                self.assertEqual(code, 1)
                self.assertIn("Gate failed", err)
                self.assertEqual(len(json.loads(out)["failed_gates"]), 1)

    def test_usage_errors(self):
        for args in [
            [],
            [CURRENT, "--max-tokens", "-1"],
            [BASE, "--max-growth", "1"],
            ["-", "--baseline", "-"],
            [CURRENT, "--html", CURRENT],
            ["-"],
            ["does-not-exist"],
        ]:
            with self.subTest(args=args):
                self.assertEqual(run(*args)[0], 2)

    def test_bad_field_does_not_leak_in_error(self):
        raw = record()
        raw["attributes"]["gen_ai.usage.output_tokens"] = "private-invalid"
        code, _, err = run("-", stdin=json.dumps(raw))
        self.assertEqual(code, 2)
        self.assertNotIn("private-", err)

    def test_default_redaction_in_all_formats(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "audit.html"
            raw = json.dumps(record())
            code, out, err = run("-", "--html", str(path), "--json", stdin=raw)
            self.assertEqual((code, err), (0, ""))
            self.assertNotIn(
                "private-", out + path.read_text(encoding="utf8") + run("-", stdin=raw)[1]
            )
            self.assertEqual(json.loads(out)["summary"]["counted"], 110)

    def test_html_names_cannot_escape_json(self):
        raw = record()
        raw["name"] = "</script><script>alert('x')</script>"
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "audit.html"
            code, _, _ = run("-", "--names", "--html", str(path), stdin=json.dumps(raw))
            self.assertEqual(code, 0)
            html = path.read_text(encoding="utf8")
            self.assertNotIn(raw["name"], html)
            self.assertIn(r"\u003c/script\u003e", html)
            self.assertNotIn("__PAYLOAD__", html)
            self.assertNotIn("private-message", html)

    def test_offline_views_share_the_unchanged_audit(self):
        raw = record()
        raw["name"] = "__OVERVIEW_JS__ & __OVERVIEW_CSS__"
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "report.html"
            code, out, err = run(
                "-", "--names", "--json", "--html", str(path), stdin=json.dumps(raw)
            )
            self.assertEqual((code, err), (0, ""))
            html = path.read_text(encoding="utf8")
        head, rest = html.split('<script type="application/json" id="data">')
        payload, script = rest.split("</script>", 1)
        self.assertEqual(json.loads(payload)["report"], json.loads(out))
        self.assertEqual(json.loads(out)["traces"][0]["spans"][0]["name"], raw["name"])
        self.assertNotIn("__OVERVIEW_", head + script)
        self.assertIn('id="brief"', head)
        self.assertIn('id="full"', head)
        self.assertIn("function briefView(", script)
        self.assertNotIn("<script src=", html)
        self.assertNotIn('rel="stylesheet"', html)

    def test_review_blocks_all_budgets_even_when_under_limit(self):
        raw = record()
        del raw["attributes"]["gen_ai.usage.output_tokens"]
        data = json.dumps(raw)
        self.assertEqual(run("-", stdin=data)[0], 0)
        for args in [
            ("-", "--strict"),
            ("-", "--max-tokens", "9999"),
            (CURRENT, "--baseline", "-", "--max-growth", "9999"),
        ]:
            code, _, err = run(*args, stdin=data)
            self.assertEqual(code, 1)
            self.assertIn("requiring review", err)

    def test_default_group_is_operation_and_name_is_opt_in(self):
        args = (CURRENT, "--baseline", BASE)
        self.assertIn("chat (chat) +600", run(*args)[1])
        self.assertIn("gateway.chat (chat) +600", run(*args, "--names")[1])
