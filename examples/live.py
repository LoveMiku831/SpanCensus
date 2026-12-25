"""Capture synthetic tool lifetimes. Pass a new file path, never a real log."""

import sys

from spancensus import LiveTracker


def result(key, value):
    return {"role": "tool", "tool_call_id": key, "content": value}


def demo(rec):
    prompt = {"role": "user", "content": "Locate the report template."}
    text = "spancensus/report.html\n" * 36
    full = result("read-1", text)
    short = result("read-1", "report.html")
    search = result("search-1", "report.py\nreport.html")
    rec.produced("read-1", text, name="Read", arguments={"file_path": "report.html"})
    rec.produced("unused", "filtered before sending")
    for k, tools in enumerate(([full], [full, search], [short, search], [], [full], [full]), 1):
        if k == 2:
            rec.produced(
                "search-1", search["content"], name="Glob", arguments={"pattern": "report.*"}
            )
        request = rec.request({"messages": [prompt, *tools]})
        rec.finish(
            request,
            {
                "input_tokens": 600 + k * 100,
                "output_tokens": 40,
                "cached_input_tokens": 512 if k > 1 else 0,
            },
        )

    # Three iterations with fresh tool IDs and identical outcomes.
    rec.boundary()
    for i in range(3):
        for action, args, value in (
            ("Read", {"file_path": "report.html"}, text),
            ("Grep", {"pattern": "missing_css_class"}, "No matches found"),
        ):
            key = f"{action}-{i + 2}"
            rec.produced(key, value, name=action, arguments=args)
            ticket = rec.request({"messages": [prompt, result(key, value)]})
            rec.finish(ticket, {"input_tokens": 400, "output_tokens": 30})


if __name__ == "__main__":
    with LiveTracker(sys.argv[1]) as tracker:
        demo(tracker)
