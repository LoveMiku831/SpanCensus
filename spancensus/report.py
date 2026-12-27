"""Self-contained local views of the same audit result."""

import json
from importlib.resources import files

from .advice import plan_replay
from .audit import GUIDE


def render_html(report: dict, *, demo: bool = False) -> str:
    payload = json.dumps(
        {
            "report": report,
            "guide": GUIDE,
            "demo": demo,
            "plan": report.get("what_if") or plan_replay(report),
        },
        ensure_ascii=True,
        separators=(",", ":"),
    )
    # The page parses data from a non-executable JSON element. HTML still recognizes closing tags.
    payload = payload.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    assets = files("spancensus")
    template = assets.joinpath("report.html").read_text(encoding="utf-8")
    # Inline the local assets first. Labels in the JSON must never act as template markers.
    for extension in ("css", "js"):
        content = assets.joinpath(f"overview.{extension}").read_text(encoding="utf-8")
        template = template.replace(f"__OVERVIEW_{extension.upper()}__", content)
    template = template.replace(
        "__CARD_JS__", assets.joinpath("card.js").read_text(encoding="utf-8")
    )
    return template.replace("__PAYLOAD__", payload)


def render_plan(report: dict) -> str:
    plan = report["what_if"]
    if not plan["available"]:
        return f"Estimate unavailable: {plan['reason']}."
    return "\n".join(
        [
            f"Trace {plan['trace_index'] + 1} / first seen in call {plan['first_call']} / "
            f"result {plan['result_index'] + 1} in the repeat ranking",
            f"Keep the first copy. Limit {plan['repeat_calls']} later copies from "
            f"{plan['tokens_per_copy']:,} to {plan['keep']:,} tokens each.",
            f"Estimated input {report['summary']['input']:,} -> {plan['projected_input']:,} "
            f"({plan['fewer_tokens']:,} fewer tokens at fixed calls).",
            f"Of those, {plan['uncached_min']:,}..{plan['uncached_max']:,} may have been outside cache reads "
            f"({plan['unknown_cache_calls']} calls with unknown cache usage).",
            "Rerun the task to check quality and cache effects before estimating cost.",
        ]
    )


def render_text(report: dict) -> str:
    totals = report["summary"]
    lines = [
        f"SpanCensus   {len(report['traces'])} trace(s) / {totals['calls']} model call(s)",
        f"Raw {totals['raw']:,} = counted {totals['counted']:,} + overlap {totals['overlap']:,} + pending {totals['pending']:,}",
        f"Counted    input {totals['input']:,} / output {totals['output']:,}",
        f"Overlap    rollups {totals['rollup']:,} / responses {totals['response']:,} / redeliveries {totals['delivery']:,}",
    ]
    if session := report.get("session"):
        lines.append(
            f"Session    {session['source']} / {session.get('tools', 0)} tools / {session.get('results', 0)} result events / {session.get('compactions', 0)} compactions"
        )
    if replay := report.get("replay"):
        summary = replay["summary"]
        encoding = "UTF-8 bytes/4 estimate" if replay["tokenizer"] == "bytes" else "o200k_base"
        lines.append(
            f"Tool text  {replay['mode']} / {encoding} / first {summary['first_tokens']:,} / repeated {summary['repeat_tokens']:,}"
        )
        lines.append(
            f"           {summary['repeat_appearances']:,} repeats / uncached range {summary['uncached_min']:,}..{summary['uncached_max']:,} (within input)"
        )
        if "delta" in replay:
            lines.append(f"           change in repeated text {replay['delta']:+,}")
        if any(summary[k] for k in ("excluded_calls", "partial_results", "unsupported_results")):
            lines.append(
                f"Coverage   {summary['excluded_calls']} calls excluded / {summary['partial_results']} partial / {summary['unsupported_results']} unsupported results"
            )
    if detection := report.get("detection"):
        d = detection["summary"]
        lines.append(
            f"Patterns   {d['read']} reads / {d['search']} searches / {d['lookup']} lookups / {d['other']} unclassified / {d['error']} errors"
        )
        lines.append(
            f"           {d['repeated_read']} repeated reads / {d['revisit']} revisits after interruption / {d['empty_search']} empty searches ({d['repeated_empty_search']} repeated) / {d['search_streak']} miss streaks / {d['loop']} loops"
        )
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
        if diagnostic := report.get("detection", {}).get("traces", {}).get(trace["id"]):
            for finding in diagnostic["findings"]:
                ref = finding.get("previous") or finding.get("first")
                where = f"#{int(ref, 16)} -> " if ref else ""
                detail = f" / {finding['length']} tools" if "length" in finding else ""
                if finding["kind"] == "loop":
                    detail += f" / period {finding['period']} x {finding['cycles']} cycles"
                lines.append(
                    f"  {trace['id'][-6:]}  {finding['kind']}   {where}#{int(finding['tool'], 16)}{detail}"
                )
        if replay := report.get("replay"):
            if live := replay["traces"][trace["id"]].get("lifecycle"):
                lines.append(
                    f"Lifecycle  {len(live['requests'])} requests / {len(live['versions'])} versions / {live['unseen']} unseen / {live['pending_usage']} pending usage / {'closed' if live['closed'] else 'open'}"
                )
                for step in live["requests"]:
                    moves = ", ".join(
                        f"{event} #{int(tool, 16)}.v{v}"
                        for event, tool, v in step["moves"]
                        if event != "repeat"
                    )
                    if moves:
                        lines.append(f"  request {step['number']}   {moves}")
            items = replay["traces"][trace["id"]]["results"]
            for item in items[:5]:
                if item["repeat_calls"]:
                    lines.append(
                        f"  {trace['id'][-6:]}/{item['tool'][-6:]} {item['name']}   {item['tokens']:,} x {item['repeat_calls']:,} repeats = {item['repeat_tokens']:,}"
                    )
        check = trace.get("verification")
        if check and (check["input_gap"] or check["output_gap"]):
            lines.append(
                f"Usage gap  {trace['id']} input {check['input_gap']:+,} / output {check['output_gap']:+,}"
            )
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
