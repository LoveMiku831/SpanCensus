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
    rec.produced("read-1", text)
    rec.produced("unused", "filtered before sending")
    for k, tools in enumerate(([full], [full, search], [short, search], [], [full], [full]), 1):
        if k == 2:
            rec.produced("search-1", search["content"])
        request = rec.request({"messages": [prompt, *tools]})
        rec.finish(
            request,
            {
                "input_tokens": 600 + k * 100,
                "output_tokens": 40,
                "cached_input_tokens": 512 if k > 1 else 0,
            },
        )


if __name__ == "__main__":
    with LiveTracker(sys.argv[1]) as tracker:
        demo(tracker)
