"""Command line interface. Exit 0 for success, 1 for a failed gate, 2 for invalid input."""

import argparse
import json
import sys
from pathlib import Path

from .audit import audit
from .detect import RULES
from .report import render_html, render_text
from .sessions import load_run


def _limit(value: str) -> int:
    if not value.isascii() or not value.isdecimal():
        raise argparse.ArgumentTypeError("expected an integer >= 0")
    return int(value)


def _load(path: str, names: bool, source: str = "auto", encoding: str = "bytes"):
    if path == "-":
        return load_run(sys.stdin, names=names, source=source, encoding=encoding)
    with Path(path).open(encoding="utf-8-sig") as stream:
        return load_run(stream, names=names, source=source, encoding=encoding)


def _parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(
        prog="spancensus",
        description="Audit OTLP, Codex, Claude Code, full requests or live captures.",
    )
    cli.add_argument("file", help="trace export, or - for stdin")
    cli.add_argument(
        "--format",
        choices=("auto", "otlp", "codex", "claude", "requests", "live"),
        default="auto",
        help="candidate format, default auto-detect",
    )
    cli.add_argument("--baseline", metavar="FILE", help="compare totals with a second export")
    cli.add_argument(
        "--names", action="store_true", help="include span names (may contain sensitive text)"
    )
    cli.add_argument("--json", action="store_true", help="print a JSON report instead of a tree")
    cli.add_argument(
        "--html", type=Path, metavar="FILE", help="also write a standalone interactive HTML report"
    )
    cli.add_argument("--strict", action="store_true", help="fail on any span requiring review")
    cli.add_argument(
        "--tokenizer",
        choices=("bytes", "o200k_base"),
        default="bytes",
        help="estimate tool text at 4 UTF-8 bytes/token or use tiktoken (first use downloads vocabulary)",
    )
    cli.add_argument(
        "--max-replay",
        type=_limit,
        metavar="N",
        help="cap repeated tool text tokens in complete request snapshots",
    )
    cli.add_argument(
        "--fail-on",
        action="append",
        choices=[r.replace("_", "-") for r in RULES],
        default=[],
        help="fail on a tool pattern, repeat to select more than one",
    )
    cli.add_argument("--max-tokens", type=_limit, metavar="N", help="maximum counted tokens")
    cli.add_argument("--max-overlap", type=_limit, metavar="N", help="maximum duplicate tokens")
    cli.add_argument(
        "--max-growth",
        type=_limit,
        metavar="N",
        help="maximum additional counted tokens over baseline",
    )
    return cli


def _gates(cli, report):
    failures = []
    summary = report["summary"]
    checks = (("counted", cli.max_tokens), ("overlap", cli.max_overlap))
    for key, limit in checks:
        if limit is not None and summary[key] > limit:
            failures.append(f"{key} {summary[key]} > {limit}")
    if cli.max_growth is not None and report["delta"]["counted"] > cli.max_growth:
        failures.append(f"growth {report['delta']['counted']} > {cli.max_growth}")
    if cli.max_replay is not None:
        replay = report.get("replay", {})
        amounts = replay.get("summary", {})
        if replay.get("mode") != "observed":
            failures.append("replay limit requires full request snapshots")
        elif any(amounts[k] for k in ("excluded_calls", "partial_results", "unsupported_results")):
            failures.append("replay limit requires complete text coverage")
        elif amounts["repeat_tokens"] > cli.max_replay:
            failures.append(f"replayed tool tokens {amounts['repeat_tokens']} > {cli.max_replay}")
    for option in dict.fromkeys(cli.fail_on):
        rule = option.replace("-", "_")
        metrics = report.get("detection", {}).get("summary", {})
        eligible = {
            "repeated_read": "read",
            "empty_search": "search",
            "repeated_empty_search": "search",
            "search_streak": "serial_search",
            "loop": "serial",
        }[rule]
        if not metrics.get(eligible):
            failures.append(f"{option} requires eligible completed tools")
        elif metrics[rule]:
            failures.append(f"{option} detected {metrics[rule]} time(s)")
    if cli.fail_on and report.get("session", {}).get("open_capture"):
        failures.append("tool detection requires a closed capture")
    if cli.strict or any(
        n is not None for n in (cli.max_growth, cli.max_tokens, cli.max_overlap, cli.max_replay)
    ):
        for label in ("summary", "baseline"):
            data = report[label]
            if data and data["review"]:
                failures.append(f"{label} has {data['review']} span(s) requiring review")
            if data and not data["calls"]:
                failures.append(f"{label} has no counted model calls")
    return failures


def main(argv=None) -> int:
    parser = _parser()
    cli = parser.parse_args(argv)
    if cli.max_growth is not None and not cli.baseline:
        parser.error("--max-growth requires --baseline")
    if cli.file == cli.baseline == "-":
        parser.error("stdin can be read only once")
    try:
        if cli.html:
            for path in (cli.file, cli.baseline):
                if path and path != "-" and cli.html.exists() and cli.html.samefile(path):
                    parser.error("HTML output must differ from the trace inputs")
        baseline = _load(cli.baseline, cli.names, encoding=cli.tokenizer) if cli.baseline else None
        report = audit(_load(cli.file, cli.names, cli.format, cli.tokenizer), baseline=baseline)
        failures = _gates(cli, report)
        report["failed_gates"] = failures
        if cli.html:
            cli.html.write_text(render_html(report), encoding="utf-8")
        print(json.dumps(report) if cli.json else render_text(report))
        for failure in failures:
            print("Gate failed: " + failure, file=sys.stderr)
        return int(bool(failures))
    except (OSError, ValueError, RecursionError) as exc:
        print(f"spancensus: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
