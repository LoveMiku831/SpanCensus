import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

try:
    import httpx
except ImportError:
    httpx = None

EXPECTED = [("transport", 1), ("usage", 1), ("alert", 2), ("transport", 2), ("usage", 2)]


@unittest.skipUnless(httpx is not None, "optional HTTPX")
class HttpxBudgetExampleTests(unittest.TestCase):
    def test_repeat_alert_precedes_second_transport_without_cancelling_requests(self):
        from examples import httpx_budget

        with patch.object(
            httpx.HTTPTransport, "handle_request", side_effect=AssertionError("real HTTP transport")
        ):
            self.assertEqual(httpx_budget.demo(), EXPECTED)

    def test_main_prints_only_event_ordinals(self):
        from examples import httpx_budget

        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            patch.object(
                httpx.HTTPTransport,
                "handle_request",
                side_effect=AssertionError("real HTTP transport"),
            ),
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            httpx_budget.main()
        output = stdout.getvalue()
        self.assertEqual(output.splitlines(), [f"{name} {number}" for name, number in EXPECTED])
        self.assertEqual(stderr.getvalue(), "")
        for sentinel in (
            httpx_budget.TOOL_ID,
            httpx_budget.TEXT,
            httpx_budget.HEADER_VALUE,
            "X-Example",
        ):
            self.assertNotIn(sentinel, output)


if __name__ == "__main__":
    unittest.main()
