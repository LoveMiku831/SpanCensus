"""Cross-check real request bodies at the HTTPX boundary. No outbound network calls."""

import argparse
import io
import json
from collections import Counter
from pathlib import Path

from spancensus import LiveTracker, audit, load_run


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
            LiveTracker(encoding=encoding, on_event=events.append) as rec,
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
        for entries in expected:
            for k, v, size, _ in entries:
                if (k, v) in prior:
                    appearances += 1
                    repeated += size
                else:
                    first_tokens += size
                prior.add((k, v))
        totals = history["summary"]
        counts["requests"] += len(expected)
        counts["first_tokens"] += first_tokens
        counts["repeated_tokens"] += repeated
        counts["repeats"] += appearances
        counts["versions"] += len(prior)
        counts["input"] += report["summary"]["input"]
        counts["mismatch"] += int(
            expected != observed
            or repeated != totals["repeat_tokens"]
            or first_tokens != totals["first_tokens"]
            or appearances != totals["repeat_appearances"]
            or [q["input"] for q in history["requests"]] != [u["prompt_tokens"] for _, u in group]
            or report["summary"]["output"] != sum(u["completion_tokens"] for _, u in group)
            or report["summary"]["review"]
            or totals["excluded_calls"]
        )
        counts["leaks"] += sum(json.dumps(s)[1:-1] in raw for s in protected if len(s) >= 8)
    if not groups:
        raise ValueError("empty recording")
    return counts


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--wire", type=Path, required=True)
    cli.add_argument("--tokenizer", choices=["bytes", "o200k_base"], default="bytes")
    args = cli.parse_args()
    result = check_wire(args.wire, args.tokenizer)
    print(json.dumps(result, indent=2))
    return int(bool(result["mismatch"] or result["leaks"]))


if __name__ == "__main__":
    raise SystemExit(main())
