"""Trace-local reconciliation with an explicit, additive evidence trail."""

from collections import defaultdict
from collections.abc import Iterable
from itertools import groupby

from .ingest import INFERENCE, WRAPPERS, Span
from .replay import summarize
from .sessions import Run

# Kept separate from rule IDs so CLI consumers can rely on short, stable identifiers.
GUIDE = {
    "open_capture": "Live capture is still open or truncated. Check for a final end event.",
    "usage_gap": "Independent totals disagree with the call records. Check for missing or partial stream events.",
    "counted": "A model call with a complete token pair. Equal amounts on separate calls are allowed.",
    "context": "A structural span. Follow its children to see the work performed.",
    "rollup": "The wrapper's input and output each match counted descendants. Sum the descendants once.",
    "response": "Same provider, response ID and token pair in this trace. Count the selected model span once.",
    "delivery": "The same trace ID and span ID arrived again. Deduplicate exports before summing.",
    "parent_gap": "Wrapper usage differs from counted descendants. Check sampling and instrumentation boundaries.",
    "no_child": "Only a wrapper reports usage here. Export the underlying inference spans to verify it.",
    "missing_usage": "Inference usage is incomplete. Capture input and output, including explicit zeroes.",
    "unknown": "Usage on an unrecognized operation. Add a supported operation or OpenInference kind.",
    "orphan": "Parent missing in this file. Check the export window or sampling configuration.",
    "response_conflict": "Same response identity with incompatible usage. Check the provider record before summing.",
    "unmatched_fetch": "A response retrieval lacks a matching inference span. Check the original generation.",
    "alias_conflict": "Two token fields disagree. Check the instrumentations that set these attributes.",
    "detail_conflict": "A token breakdown exceeds its parent total. Check inclusive cache and reasoning semantics.",
    "nested": "Equal nested model usage without two comparable response IDs. Both kept. Verify the SDK and gateway.",
    "no_usage": "No supported usage was observed. Check the exporter and selected time window.",
}


def _tree(spans: dict[str, Span]) -> tuple[list[tuple[Span, int]], dict[str, list[str]]]:
    children = defaultdict(list)
    for span in sorted(spans.values(), key=lambda s: (s.start, s.span_id)):
        parent = span.parent_id if span.parent_id in spans else None
        children[parent].append(span.span_id)
    # No recursion limit for deep harness traces. Every node has at most one parent.
    stack = [(key, 0) for key in reversed(children[None])]
    ordered = []
    while stack:
        key, depth = stack.pop()
        ordered.append((spans[key], depth))
        stack.extend((child, depth + 1) for child in reversed(children[key]))
    if len(ordered) != len(spans):
        raise ValueError("cycle in span parents")
    return ordered, children


def _responses(ordered: list[tuple[Span, int]]) -> tuple[dict[str, str], set[str]]:
    groups = defaultdict(list)
    for span, depth in ordered:
        if span.response_key and span.operation in INFERENCE and not span.aggregate:
            groups[span.response_key].append((span, depth))
    chosen = {}
    conflicts = set()
    for key, group in groups.items():
        complete = [(s, depth) for s, depth in group if s.complete and not s.conflicting_alias]
        if not complete:
            continue
        if len({s.pair for s, _ in complete}) > 1:
            conflicts.add(key)
        else:
            # Prefer the deeper instrumentation layer, then richer metadata, then time/ID.
            def priority(item):
                s, depth = item
                details = sum(x is not None for x in (s.cache_read, s.cache_write, s.reasoning))
                return -depth, -details, s.start, s.span_id

            chosen[key] = min(complete, key=priority)[0].span_id
    return chosen, conflicts


def _decide(span, child_pair, child_calls, target, conflicts):
    if span.conflicting_alias:
        return "alias_conflict"
    if not span.has_usage and span.operation not in INFERENCE:
        if any(v is not None for v in (span.cache_read, span.cache_write, span.reasoning)):
            return "missing_usage"
        return "context"
    if not span.complete:
        return "missing_usage"
    if span.aggregate or span.operation in WRAPPERS:
        if not child_calls:
            return "no_child"
        return "rollup" if span.pair == child_pair else "parent_gap"
    if span.operation in INFERENCE or span.operation == "fetch_response":
        if span.response_key in conflicts:
            return "response_conflict"
        if target and span.span_id != target.span_id:
            return "response" if target.pair == span.pair else "response_conflict"
        if span.operation == "fetch_response":
            return "unmatched_fetch"
        return "counted"
    return "unknown"


def _trace(records: Iterable[Span]) -> dict:
    spans = {}
    copies = defaultdict(int)
    for span in records:
        if span.span_id in spans:
            if spans[span.span_id] != span:
                raise ValueError("conflicting records share a trace ID and span ID")
            copies[span.span_id] += 1
        else:
            spans[span.span_id] = span

    ordered, children = _tree(spans)
    chosen, conflicts = _responses(ordered)
    start = min((s.start for s in spans.values() if s.start), default=0)
    rows = {}
    # Post-order computes each subtree once. Reports retain pre-order for stable navigation.
    for span, depth in reversed(ordered):
        key = span.span_id
        kids = [rows[k] for k in children[key]]
        child_pair = (sum(k["tree_input"] for k in kids), sum(k["tree_output"] for k in kids))
        child_calls = sum(k["tree_calls"] for k in kids)
        target = spans.get(chosen.get(span.response_key))
        decision = _decide(span, child_pair, child_calls, target, conflicts)
        issues = []
        if decision not in {"counted", "context", "response", "rollup"}:
            issues.append(decision)
        if span.parent_id and span.parent_id not in spans:
            issues.append("orphan")
        inp, out = span.pair
        if (span.cache_read or 0) + (span.cache_write or 0) > inp or (span.reasoning or 0) > out:
            issues.append("detail_conflict")
        selected = decision == "counted"
        if selected and child_calls and child_pair == span.pair:
            # Distinct provider IDs on nested calls are evidence of separate work.
            if not span.response_key or not all(k["_identified"] for k in kids):
                issues.append("nested")
        pair = span.pair if selected else (0, 0)
        reported = span.reported
        repeated = reported * copies[key]
        excluded = decision in {"rollup", "response"}
        rows[key] = {
            "id": key,
            "parent": span.parent_id,
            "operation": span.operation,
            "name": span.name,
            "depth": depth,
            "offset_ms": round((span.start - start) / 1e6, 4) if span.start else None,
            "duration_ms": round((span.end - span.start) / 1e6, 4) if span.start else None,
            "input": span.input,
            "output": span.output,
            "total": span.total,
            "cache_read": span.cache_read,
            "cache_write": span.cache_write,
            "reasoning": span.reasoning,
            "decision": decision,
            "issues": issues,
            "copies": copies[key],
            "target": target.span_id if target and decision == "response" else None,
            "raw": reported + repeated,
            "counted": sum(pair),
            "overlap": repeated + (reported if excluded else 0),
            "pending": 0 if selected or excluded else reported,
            "tree_input": pair[0] + child_pair[0],
            "tree_output": pair[1] + child_pair[1],
            "tree_calls": int(selected) + child_calls,
            "_identified": (not selected or bool(span.response_key))
            and all(k["_identified"] for k in kids),
        }
    result = [rows[s.span_id] for s, _ in ordered]
    for row in result:
        del row["_identified"]
    if not any(s.has_usage for s in spans.values()):
        result[0]["issues"].append("no_usage")
    return {"id": ordered[0][0].trace_id, "spans": result, "summary": _summary(result)}


def _summary(rows: list[dict]) -> dict:
    kept = [r for r in rows if r["decision"] == "counted"]
    totals = {
        k: sum(r[k] for r in rows) for k in ("raw", "counted", "overlap", "pending", "copies")
    }
    for k in ("input", "output", "cache_read", "cache_write", "reasoning"):
        values = [r[k] for r in kept if r[k] is not None]
        totals[k] = sum(values) if values or k in ("input", "output") else None
    for rule in ("rollup", "response"):
        totals[rule] = sum(
            (r["input"] or 0) + (r["output"] or 0) for r in rows if r["decision"] == rule
        )
    totals["delivery"] = totals["overlap"] - totals["rollup"] - totals["response"]
    totals["review"] = sum(bool(r["issues"]) for r in rows)
    totals["calls"] = len(kept)
    totals["spans"] = len(rows)
    return totals


def _groups(traces: list[dict]) -> dict:
    groups = defaultdict(lambda: {"calls": 0, "input": 0, "output": 0, "counted": 0})
    for trace in traces:
        for row in trace["spans"]:
            if row["decision"] == "counted":
                group = groups[(row["operation"], row["name"])]
                group["calls"] += 1
                for field in ("input", "output", "counted"):
                    group[field] += row[field] or 0
    return groups


def _compare(before: list[dict], after: list[dict]) -> list[dict]:
    """Group by operation and optional display name, never by a trace-specific ID."""
    previous, current = _groups(before), _groups(after)
    changes = []
    for key in sorted(previous.keys() | current.keys()):
        a, b = previous[key], current[key]
        if a != b:
            changes.append(
                {
                    "operation": key[0],
                    "name": key[1],
                    "before": a,
                    "after": b,
                    "delta": {k: b[k] - a[k] for k in a},
                }
            )
    return sorted(changes, key=lambda x: -abs(x["delta"]["counted"]))


def audit(spans: Iterable[Span], *, baseline: Iterable[Span] | None = None) -> dict:
    """Build a JSON-ready report. Comparisons are for the complete input files."""
    ordered = sorted(spans, key=lambda s: s.trace_id)
    if not ordered:
        raise ValueError("no spans in input")
    traces = [_trace(group) for _, group in groupby(ordered, key=lambda s: s.trace_id)]
    if isinstance(spans, Run):
        for trace in traces:
            if spans.stats.get("open_capture"):
                trace["spans"][0]["issues"].append("open_capture")
                trace["summary"] = _summary(trace["spans"])
            if check := spans.checks.get(trace["id"]):
                trace["verification"] = check
                if check["input_gap"] or check["output_gap"]:
                    trace["spans"][0]["issues"].append("usage_gap")
                    trace["summary"] = _summary(trace["spans"])
    totals = _summary([span for trace in traces for span in trace["spans"]])
    if totals["raw"] > 2**53 - 1:
        raise ValueError("token sum exceeds the report's exact integer range")
    report = {
        "schema": 1,
        "summary": totals,
        "traces": traces,
        "baseline": None,
        "delta": None,
        "changes": [],
    }
    if isinstance(spans, Run) and spans.source != "otlp":
        report["session"] = {"source": spans.source, **spans.stats}
        report["replay"] = summarize(spans.histories, spans.source, spans.encoding)
        if spans.detection:
            metrics = defaultdict(int)
            for item in spans.detection.values():
                for key, value in item["summary"].items():
                    metrics[key] += value
            report["detection"] = dict(summary=dict(metrics), traces=spans.detection)
    if baseline is not None:
        previous = audit(baseline)
        before = previous["summary"]
        if "replay" in previous and "replay" in report:
            old, new = previous["replay"], report["replay"]
            if old["mode"] == new["mode"] and old["tokenizer"] == new["tokenizer"]:
                new["delta"] = new["summary"]["repeat_tokens"] - old["summary"]["repeat_tokens"]
        report["changes"] = _compare(previous["traces"], traces)
        report["baseline"] = before
        report["delta"] = {
            k: v - before[k] for k, v in totals.items() if v is not None and before[k] is not None
        }
    return report
