"""Cross-check captures offline or opt in to fetching pinned public tool recordings."""

import argparse
import io
import json
from collections import Counter
from pathlib import Path

from spancensus import LiveTracker, ReplayBudget, audit, load_run, plan_replay


def check_wire(path, encoding):
    import httpx
    import yaml

    if encoding == "o200k_base":
        import tiktoken

        bpe = tiktoken.get_encoding(encoding)

    groups = []
    for pair in yaml.safe_load(path.read_text(encoding="utf-8"))["interactions"]:
        body = pair["request"]["parsed_body"]
        if len(body["messages"]) == 1:
            groups.append([])
        groups[-1].append((body, pair["response"]["parsed_body"]["usage"]))

    counts = Counter(sessions=len(groups))
    for group in groups:
        events, expected, seen = [], [], {}
        alerts = []
        budget = ReplayBudget(0, alerts.append)

        def record(event, events=events, budget=budget):
            events.append(event)
            budget(event)

        protected = set()
        pending = []

        iterator = iter(group)

        def intercept(request, events=events, pairs=iterator):
            # The corresponding event must be available before the transport sees the body.
            body, usage = next(pairs)
            if events[-1]["event"] != "request" or json.loads(request.content) != body:
                raise ValueError("request boundary mismatch")
            counts["transport_checks"] += 1
            return httpx.Response(200, json={"usage": usage})

        with (
            LiveTracker(encoding=encoding, on_event=record) as rec,
            httpx.Client(
                transport=httpx.MockTransport(intercept),
                event_hooks={"request": [rec.httpx_request]},
            ) as client,
        ):
            for body, _ in group:
                current = []
                for m in body["messages"]:
                    if m["role"] != "tool":
                        continue
                    key, content = m["tool_call_id"], m["content"]
                    protected.update((key, content))
                    size = (
                        len(bpe.encode_ordinary(content))
                        if encoding == "o200k_base"
                        else (len(content.encode()) + 3) // 4
                    )
                    first = key not in seen
                    if first:
                        seen[key] = []
                    if content not in seen[key]:
                        seen[key].append(content)
                    current.append(
                        (
                            list(seen).index(key) + 1,
                            seen[key].index(content) + 1,
                            size,
                            len(content.encode()),
                        )
                    )
                response = client.post("https://offline.invalid/v1/chat/completions", json=body)
                pending.append(
                    (response.request.extensions["spancensus"], response.json()["usage"])
                )
                expected.append(current)
            for ticket, values in reversed(pending):
                rec.finish(ticket, values)
        raw = "\n".join(json.dumps(e) for e in events)
        report = audit(load_run(io.StringIO(raw)))
        history = next(iter(report["replay"]["traces"].values()))
        observed = [
            [(i["tool"], i["version"], i["tokens"], i["bytes"]) for i in e["items"]]
            for e in events
            if e["event"] == "request"
        ]
        repeated = first_tokens = appearances = 0
        prior = set()
        repeats_by_result = Counter()
        first_alert = None
        for number, entries in enumerate(expected, 1):
            for k, v, size, _ in entries:
                if (k, v) in prior:
                    appearances += 1
                    repeated += size
                    repeats_by_result[k, v, size] += 1
                    first_alert = first_alert or number
                else:
                    first_tokens += size
                prior.add((k, v))
        totals = history["summary"]
        trial = plan_replay(report, 16)
        reduction = 0
        if repeats_by_result:
            target = max(repeats_by_result, key=lambda x: x[2] * repeats_by_result[x])
            reduction = max(0, target[2] - 16) * repeats_by_result[target]
        counts["budget_alerts"] += len(alerts)
        counts["projected_reduction_at_16"] += trial.get("fewer_tokens", 0)
        counts["requests"] += len(expected)
        counts["first_tokens"] += first_tokens
        counts["repeated_tokens"] += repeated
        counts["repeats"] += appearances
        counts["versions"] += len(prior)
        counts["input"] += report["summary"]["input"]
        counts["mismatch"] += int(
            expected != observed
            or budget.used != repeated
            or [a["request"] for a in alerts] != ([first_alert] if first_alert else [])
            or trial["available"] != bool(repeated)
            or trial.get("fewer_tokens", 0) != reduction
            or repeated != totals["repeat_tokens"]
            or first_tokens != totals["first_tokens"]
            or appearances != totals["repeat_appearances"]
            or [q["input"] for q in history["requests"]] != [u["prompt_tokens"] for _, u in group]
            or report["summary"]["output"] != sum(u["completion_tokens"] for _, u in group)
            or report["summary"]["review"]
            or totals["excluded_calls"]
        )
        outputs = raw + json.dumps([alerts, trial])
        counts["leaks"] += sum(json.dumps(s)[1:-1] in outputs for s in protected if len(s) >= 8)
    if not groups:
        raise ValueError("empty recording")
    return counts


_TOOLS = "https://raw.githubusercontent.com/taqu/ast-tool/089bfb4f7b90fcda59f0ea8a1afeb554cf678b33/experimental/traces_noskill"
_CLAUDE = "https://raw.githubusercontent.com/MadAppGang/claude-code/6097ad4643f23b7645a9c99c329887b623b32e57/autotest/subagents/results/run-20260209-174657/explore-01/run1-transcript.jsonl"


def _get(url):
    import time
    from urllib.request import urlopen

    for retry in range(3):
        try:
            with urlopen(url, timeout=18) as stream:
                return [json.loads(line) for line in stream if line.strip()]
        except OSError:
            if retry == 2:
                raise
            time.sleep(retry + 1)


def _samples():
    from concurrent.futures import ThreadPoolExecutor

    files = [f"{_TOOLS}/level{level}-{i:03}.jsonl" for level in range(1, 6) for i in range(1, 9)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for records in pool.map(_get, files):
            yield [r for r in records if r["event"] == "tool_call"]


def check_public():
    """Compare to direct, unhashed structured tool pairs from pinned recorded tasks."""
    totals = Counter(mismatch=0)
    for rows in _samples():
        events = []
        misses = []
        pairs = []
        last_read = {}
        with LiveTracker(on_event=events.append) as live:
            for position, row in enumerate(rows, 1):
                name, args, out = row["tool"], row["input"], row["output"]
                if row["sequence"] != position:
                    raise ValueError("unexpected order")
                if row["success"] and name == "Read":
                    key = json.dumps(args, sort_keys=True)
                    previous = last_read.get(key)
                    if previous and previous[1] == out:
                        pairs.append((previous[0], position))
                    last_read[key] = (position, out)
                if (
                    row["success"]
                    and name in ("Glob", "Grep")
                    and out in ("No matches found", "No files found")
                ):
                    misses.append(position)
                # These are recorded intervals, not reconstructed model batches.
                overlap = any(
                    other is not row
                    and other["started_at"] < row["ended_at"]
                    and row["started_at"] < other["ended_at"]
                    for other in rows
                )
                live.produced(
                    str(position),
                    out,
                    name=name,
                    arguments=args,
                    is_error=not row["success"],
                    parallel=overlap,
                )
        report = audit(load_run(io.StringIO(json.dumps(events))))
        findings = next(iter(report["detection"]["traces"].values()))["findings"]
        # Tool-only captures have a root span at ordinal 1, then tools in record order.
        actual_pairs = [
            (int(f["previous"], 16) - 1, int(f["tool"], 16) - 1)
            for f in findings
            if f["kind"] in ("repeated_read", "revisit")
        ]
        actual_misses = [int(f["tool"], 16) - 1 for f in findings if f["kind"] == "empty_search"]
        totals.update(report["detection"]["summary"])
        totals["recordings"] += 1
        totals["calls"] += len(rows)
        totals["direct_read_pairs"] += len(pairs)
        totals["direct_empty"] += len(misses)
        totals["mismatch"] += int(actual_pairs != pairs or actual_misses != misses)
    # Separate Claude stream using the native session adapter.
    stream = _get(_CLAUDE)
    claude = audit(load_run(io.StringIO(json.dumps(stream)), source="claude"))
    summary = claude["detection"]["summary"]
    totals["claude_grep"] = summary["search"]
    totals["claude_empty"] = summary["empty_search"]
    totals["mismatch"] += int(summary["search"] != 4 or summary["empty_search"] != 2)
    return totals


def check_local():
    """Execute controlled reads and exact-string searches on the checkout, without a model."""
    events = []
    path = Path(__file__).resolve().parents[1] / "LICENSE"
    query = "SPANCENSUS_INTENTIONAL_MISS_917"
    with LiveTracker(on_event=events.append) as live:
        for i in range(4):
            text = path.read_text(encoding="utf-8")
            live.produced(f"read-{i}", text, name="Read", arguments={"file_path": str(path)})
            hits = [line for line in path.read_text(encoding="utf-8").splitlines() if query in line]
            if hits:
                raise ValueError("expected an absent term")
            live.produced(
                f"grep-{i}",
                json.dumps(hits),
                name="Grep",
                arguments={"pattern": query, "path": str(path)},
            )
        live.boundary()
        for i, term in enumerate(("License", "Copyright", "permission")):
            hits = [
                line
                for line in path.read_text(encoding="utf-8").splitlines()
                if term.casefold() in line.casefold()
            ]
            if not hits:
                raise ValueError("control query unexpectedly empty")
            live.produced(
                f"hit-{i}",
                json.dumps(hits),
                name="Grep",
                arguments={"pattern": term, "path": str(path)},
            )
    raw = json.dumps(events)
    analysis = audit(load_run(io.StringIO(raw)))["detection"]
    cycles = [f for f in next(iter(analysis["traces"].values()))["findings"] if f["kind"] == "loop"]
    metrics = analysis["summary"]
    return dict(
        **metrics,
        mismatch=int(
            metrics["repeated_read"] != 3
            or metrics["empty_search"] != 4
            or metrics["repeated_empty_search"] != 3
            or [(f["period"], f["cycles"]) for f in cycles] != [(2, 4)]
            or [e["seq"] for e in events if "loop" in e.get("alerts", [])] != [6]
            or query in raw
            or json.dumps(str(path))[1:-1] in raw
        ),
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--wire", type=Path)
    cli.add_argument(
        "--public-tools",
        action="store_true",
        help="fetch pinned public GitHub transcripts for in-memory comparison",
    )
    cli.add_argument(
        "--local-tools", action="store_true", help="exercise actual reads and searches"
    )
    cli.add_argument("--tokenizer", choices=["bytes", "o200k_base"], default="bytes")
    args = cli.parse_args()
    results = {}
    if args.wire:
        results["wire"] = check_wire(args.wire, args.tokenizer)
    if args.local_tools:
        results["controlled"] = check_local()
    if args.public_tools:
        results["public"] = check_public()
    if not results:
        cli.error("select at least one check")
    print(json.dumps(results, indent=2))
    return int(any(r["mismatch"] or r.get("leaks") for r in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
