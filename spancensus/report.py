"""Self-contained local views of the same audit result."""

import json
from importlib.resources import files

from .audit import GUIDE


def render_html(report: dict) -> str:
    payload = json.dumps(
        {"report": report, "guide": GUIDE}, ensure_ascii=True, separators=(",", ":")
    )
    # The page parses data from a non-executable JSON element. HTML still recognizes closing tags.
    payload = payload.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    return (
        files("spancensus")
        .joinpath("report.html")
        .read_text(encoding="utf-8")
        .replace("__PAYLOAD__", payload)
    )


def render_text(report: dict) -> str:
    totals = report["summary"]
    lines = [
        f"SpanCensus   {len(report['traces'])} trace(s) / {totals['calls']} model call(s)",
        f"Raw {totals['raw']:,} = counted {totals['counted']:,} + overlap {totals['overlap']:,} + pending {totals['pending']:,}",
        f"Counted    input {totals['input']:,} / output {totals['output']:,}",
        f"Overlap    rollups {totals['rollup']:,} / responses {totals['response']:,} / redeliveries {totals['delivery']:,}",
    ]
    if delta := report["delta"]:
        lines.append(
            "Change     "
            + " / ".join(f"{k} {delta[k]:+,}" for k in ("raw", "counted", "overlap", "pending"))
        )
        if report["baseline"]["review"]:
            lines.append(f"Baseline   {report['baseline']['review']} span(s) require review")
        for change in report["changes"]:
            diff = change["delta"]
            lines.append(
                f"  {change['name']} ({change['operation']}) {diff['counted']:+,}"
                f"   input {diff['input']:+,} / output {diff['output']:+,} / calls {diff['calls']:+,}"
            )
    issues = set()
    for trace in report["traces"]:
        lines.extend(["", f"Trace {trace['id']}", "      Own    Subtree   Decision           Span"])
        for span in trace["spans"]:
            decision = span["decision"] + (f" +{span['copies']} dup" if span["copies"] else "")
            tree = span["tree_input"] + span["tree_output"]
            indent = "  " * min(30, span["depth"])
            flags = " !" if span["issues"] else ""
            lines.append(
                f"{span['counted']:>9,} {tree:>10,}   {decision:<18} {indent}{span['name']}{flags}"
            )
            issues.update(span["issues"])
    if issues:
        lines.extend(["", "Review required"] + [f"  {i}: {GUIDE[i]}" for i in sorted(issues)])
    return "\n".join(lines)
