"""Synthetic community queue tests. No network, public posts or real contributor data."""

import unittest
from datetime import UTC, datetime, timedelta

from scripts.community import reservation, summary

START = datetime(2026, 1, 1, tzinfo=UTC)


def item(*labels, assigned=False, number=1):
    return {
        "number": number,
        "labels": [{"name": name} for name in labels],
        "assignees": [{"login": "first"}] if assigned else [],
        "comments": 1,
    }


def note(text="I'd like to take this", author="first", days=0, **extra):
    return {
        "user": {"type": "User", "login": author},
        "body": text,
        "created_at": (START + timedelta(days=days)).isoformat(),
        **extra,
    }


class CommunityTests(unittest.TestCase):
    def test_first_explicit_claim_wins_until_owner_reopens(self):
        issue = item("help wanted", "claimed", assigned=True)
        comments = [note(), note("Open for claims", "other"), note("我来认领", "other")]
        self.assertEqual(reservation(issue, comments, START), "Reserved")
        comments.extend(
            [
                note("Open for claims", "owner", author_association="OWNER"),
                note("我来认领", "other"),
            ]
        )
        self.assertEqual(reservation(issue, comments, START), "Resolve assignment conflict")
        self.assertIn("Confirm claim", reservation(item("help wanted"), comments, START))

    def test_only_the_claimants_explicit_progress_renews_the_clock(self):
        issue = item("claimed", assigned=True)
        comments = [
            note("我来认领"),
            note("Progress: done", "other", 6),
            note("我来认领", "other", 6),
            note("Progress:   ", days=6),
            note("Any thoughts?", days=6),
        ]
        end = START + timedelta(days=7)
        self.assertEqual(reservation(issue, comments, end - timedelta(seconds=1)), "Reserved")
        self.assertIn("7 days", reservation(issue, comments, end))
        for text in ("进展：已复现", "Progress: regression reproduced"):
            renewed = [*comments, note(text, days=6)]
            self.assertEqual(reservation(issue, renewed, end), "Reserved")
            self.assertIn("7 days", reservation(issue, renewed, end + timedelta(days=6)))

    def test_no_automatic_claim_from_quotes_bots_edits_or_missing_users(self):
        bot = note()
        bot["user"]["type"] = "Bot"
        for comment in [
            bot,
            note("> I'd like to take this"),
            note(updated_at="2026-01-01T00:02:00Z"),
            {"user": None},
        ]:
            self.assertIn("Check discussion", reservation(item("help wanted"), [comment], START))
        self.assertIn("Check discussion", reservation(item("claimed"), [], START))
        self.assertEqual(reservation(item("help wanted"), [], START), "No visible claim")

    def test_summary_omits_untrusted_fields_and_preserves_open_drafts(self):
        secret = "private-marker"
        issues = [
            dict(item("claimed"), title=secret, body=secret),
            item("maintainer", "help wanted", number=2),
            {"number": 3, "pull_request": {}},
            item("bug", number=4),
            item("help wanted", number=5),
            dict(item("help wanted", number=6), comments=0),
        ]
        pulls = [
            {"number": 3, "draft": True, "body": "Fixes #1 " + secret},
            {"number": 7, "draft": False, "body": None},
        ]
        calls = []

        def comments(number):
            calls.append(number)
            return [note(secret), note()]

        report = summary(issues, pulls, comments, START)
        self.assertEqual(calls, [5])
        self.assertNotIn(secret, report)
        self.assertNotIn("first", report)
        self.assertEqual(report.count("[#3]"), 1)
        self.assertIn("/pull/3)", report)
        self.assertIn("/issues/1)", report)
        for label in ("Draft", "keep reserved", "Maintainer", "Triage", "Confirm", "Review code"):
            self.assertIn(label, report)

    def test_partial_reference_protects_a_claim_while_review_is_pending(self):
        issue = item("help wanted", "claimed", assigned=True)
        pr = {"number": 2, "body": "Refs #1", "draft": False}
        report = summary([issue], [pr], None, START + timedelta(days=8))
        self.assertIn("keep reserved", report)
        self.assertNotIn("elapsed", report)

    def test_empty_queue(self):
        report = summary([], [], None, START)
        self.assertIn("No open issues", report)
        self.assertIn("No open pull requests", report)
