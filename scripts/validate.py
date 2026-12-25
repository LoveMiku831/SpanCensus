"""Local, aggregate-only cross-checks. Never write transcripts or their identifiers."""

import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from spancensus import audit, load_run


def codex(folder, before):
    counts = Counter()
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
            run = load_run(stream, source="codex")
        report = audit(run)
        stats = report["summary"]
        counts["sessions"] += 1
        counts["records"] += len(records)
        counts["results"] += run.stats["results"]
        counts["compactions"] += run.stats["compactions"]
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-dir", type=Path)
    parser.add_argument(
        "--before",
        type=datetime.fromisoformat,
        help="exclude files modified at or after this ISO timestamp",
    )
    parser.add_argument("--claude", type=Path, help="single public Claude stream recording")
    args = parser.parse_args()
    results = {}
    if args.codex_dir:
        results["codex"] = codex(args.codex_dir, args.before.timestamp() if args.before else None)
    if args.claude:
        results["claude"] = claude(args.claude)
    if not results:
        parser.error("select at least one corpus")
    print(json.dumps(results, indent=2))
    return int(any(row["mismatch"] for row in results.values()))


if __name__ == "__main__":
    raise SystemExit(main())
