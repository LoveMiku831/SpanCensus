"""Local cross-checks. Never write transcripts or their original identifiers."""

import argparse
import io
import json
from collections import Counter
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from spancensus import Run, audit, load_run
from spancensus.report import render_html


def _private_report(runs, target, encoding):
    """Rekey every trace so even shared prefixes remain independent samples."""
    combined = Run([], "codex", encoding=encoding)
    for run in sorted(
        runs, key=lambda r: -sum(h["summary"]["repeat_tokens"] for h in r.histories.values())
    ):
        combined.stats.update(run.stats)
        ids = {}
        for old, history in run.histories.items():
            new = f"{len(combined.histories) + 1:032x}"
            ids[old] = new
            combined.histories[new] = history
            if old in run.detection:
                combined.detection[new] = run.detection[old]
            if old in run.checks:
                combined.checks[new] = run.checks[old]
        combined.spans.extend(replace(s, trace_id=ids[s.trace_id]) for s in run)
    if target.suffix.lower() != ".html" or target.is_symlink():
        raise ValueError("select an HTML output file")
    target.write_text(render_html(audit(combined)), encoding="utf-8")


def codex(folder, before, encoding, target=None):
    counts = Counter()
    runs = []
    for path in sorted(folder.rglob("*.jsonl")):
        if before is not None and path.stat().st_mtime >= before:
            continue
        with path.open(encoding="utf-8-sig") as stream:
            # Independent reference, read only the native per-response records.
            records = []
            timestamp = None
            for line in stream:
                if not line.strip():
                    continue
                row = json.loads(line)
                timestamp = row.get("timestamp") or timestamp
                if row.get("type") == "token_usage_record":
                    records.append(row["payload"])
            # Windows can defer the mtime change until an active handle closes.
            if (
                before is not None
                and timestamp
                and datetime.fromisoformat(timestamp).timestamp() >= before
            ):
                continue
            counts["files"] += 1
            if not records:
                counts["no_native_records"] += 1
                continue
            stream.seek(0)
            run = load_run(stream, source="codex", encoding=encoding)
        report = audit(run)
        if target:
            runs.append(run)
        stats = report["summary"]
        counts["sessions"] += 1
        counts["records"] += len(records)
        counts["result_events"] += run.stats["results"]
        counts["compactions"] += run.stats["compactions"]
        metrics = report["replay"]["summary"]
        counts.update(metrics)
        counts.update({"patterns_" + k: v for k, v in report["detection"]["summary"].items()})
        counts["provider_input"] += stats["input"]
        counts["sessions_with_reuse"] += int(metrics["repeat_tokens"] > 0)
        for horizon in (1, 5, 10):
            counts[f"repeat_at_{horizon}"] += sum(
                item["tokens"] * min(horizon, item["repeat_calls"])
                for history in run.histories.values()
                for item in history["results"]
            )
        counts["above_256"] += sum(
            max(0, item["tokens"] - 256) * item["repeat_calls"]
            for history in run.histories.values()
            for item in history["results"]
        )
        first, last = records[0], records[-1]
        direct = True
        matches = True
        for field in ("input", "output"):
            k = field + "_tokens"
            summed = sum(r["usage"][k] for r in records)
            matches &= summed == stats[field]
            if all(r.get("thread_token_usage") for r in (first, last)):
                offset = first["thread_token_usage"][k] - first["usage"][k]
                direct &= offset == 0
                matches &= last["thread_token_usage"][k] - offset == summed
            else:
                matches = False
        counts["inherited_or_partial"] += int(not direct)
        counts["one_record"] += int(len(records) == 1)
        counts["mismatch"] += int(
            not matches or stats["calls"] != len(records) or bool(stats["review"])
        )
    if not counts["sessions"]:
        raise ValueError("no Codex native sessions in selection")
    if target:
        _private_report(runs, target, encoding)
    return counts


def claude(path):
    with path.open(encoding="utf-8-sig") as stream:
        rows = [json.loads(line) for line in stream if line.strip()]
        stream.seek(0)
        report = audit(load_run(stream, source="claude"))
    messages = [r["message"] for r in rows if r["type"] == "assistant"]
    distinct = {m["id"]: m["usage"] for m in messages}
    ends = [r["usage"] for r in rows if r["type"] == "result"]

    def total(usage):
        return sum(
            usage.get(k, 0)
            for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
        )

    counted = report["summary"]
    mismatch = (
        counted["input"] != sum(map(total, distinct.values()))
        or counted["output"] != sum(u["output_tokens"] for u in distinct.values())
        or counted["calls"] != len(distinct)
    )
    stats = dict(
        rows=len(messages),
        messages=len(distinct),
        results=report["session"].get("results", 0),
        input_counted=counted["input"],
        output_counted=counted["output"],
    )
    if ends:
        stats["input_gap"] = sum(map(total, ends)) - counted["input"]
        stats["output_gap"] = sum(e["output_tokens"] for e in ends) - counted["output"]
        for key in ("input_gap", "output_gap"):
            mismatch |= stats[key] != sum(
                t.get("verification", {}).get(key, 0) for t in report["traces"]
            )
        if stats["input_gap"] or stats["output_gap"]:
            mismatch |= not counted["review"]
    return dict(**stats, mismatch=int(mismatch))


def wire(path, encoding):
    """Independent cross-check on Pydantic AI's recorded tool-search eval."""
    import yaml

    if encoding == "o200k_base":
        import tiktoken

        encoder = tiktoken.get_encoding(encoding)

    rows = []
    seen = set()
    repeated = appearances = total = group = 0
    for i, interaction in enumerate(
        yaml.safe_load(path.read_text(encoding="utf-8"))["interactions"]
    ):
        request = interaction["request"]["parsed_body"]
        response = interaction["response"]["parsed_body"]
        messages = request["messages"]
        if len(messages) == 1:
            group += 1
            seen.clear()
        for msg in messages:
            if msg["role"] == "tool":
                content = msg["content"]
                key = (msg["tool_call_id"], content)
                if key in seen:
                    appearances += 1
                    repeated += (
                        len(encoder.encode_ordinary(content))
                        if encoding == "o200k_base"
                        else (len(content.encode()) + 3) // 4
                    )
                seen.add(key)
        total += response["usage"]["prompt_tokens"]
        rows.append(
            dict(
                type="request",
                request_id=str(i),
                session_id=str(group),
                messages=messages,
                usage=response["usage"],
            )
        )
    report = audit(load_run(io.StringIO(json.dumps(rows)), encoding=encoding))
    metrics = report["replay"]["summary"]
    mismatch = (
        metrics["repeat_tokens"] != repeated
        or metrics["repeat_appearances"] != appearances
        or report["summary"]["input"] != total
        or metrics["excluded_calls"] != 0
    )
    return dict(
        requests=len(rows), sessions=group, provider_input=total, **metrics, mismatch=int(mismatch)
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-dir", type=Path)
    parser.add_argument(
        "--codex-html",
        type=Path,
        help="optional private, de-identified report sorted by estimated replay",
    )
    parser.add_argument(
        "--before",
        type=datetime.fromisoformat,
        help="exclude files modified at or after this ISO timestamp",
    )
    parser.add_argument("--claude", type=Path, help="single public Claude stream recording")
    parser.add_argument("--wire", type=Path, help="Pydantic AI tool search cassette")
    parser.add_argument("--tokenizer", choices=["bytes", "o200k_base"], default="bytes")
    args = parser.parse_args()
    if args.codex_html and not args.codex_dir:
        parser.error("--codex-html requires --codex-dir")
    results = {}
    if args.codex_dir:
        results["codex"] = codex(
            args.codex_dir,
            args.before.timestamp() if args.before else None,
            args.tokenizer,
            args.codex_html,
        )
    if args.wire:
        results["requests"] = wire(args.wire, args.tokenizer)
    if args.claude:
        results["claude"] = claude(args.claude)
    if not results:
        parser.error("select at least one corpus")
    print(json.dumps(results, indent=2))
    return int(any(row["mismatch"] for row in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
