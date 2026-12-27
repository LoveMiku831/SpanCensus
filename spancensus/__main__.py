"""Command line interface. Exit 0 for success, 1 for a failed gate, 2 for invalid input."""

import argparse
import json
import os
import stat
import sys
from pathlib import Path

from .advice import plan_replay
from .audit import audit
from .detect import RULES
from .report import render_html, render_plan, render_text
from .sessions import load_requests, load_run


def _session_files(base: Path, source: str):
    """Inspect metadata only. Skip links, including Windows directory junctions."""
    pending = [base]
    while pending:
        path = pending.pop()
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or (
            getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            continue
        if stat.S_ISDIR(info.st_mode):
            if source == "codex" or path == base or path.parent == base:
                pending.extend(path.iterdir())
        elif stat.S_ISREG(info.st_mode) and path.name.endswith(".jsonl"):
            if source == "codex" and path.name.startswith("rollout-"):
                yield info.st_mtime_ns, path
            elif (
                source == "claude"
                and path.parent.parent == base
                and not path.name.startswith("agent-")
            ):
                yield info.st_mtime_ns, path


def _latest(source: str) -> Path:
    """Choose a unique newest transcript without breaking ties with private filenames."""
    if source == "codex":
        base = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"
    else:
        base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    newest = None
    tied = False
    for mtime, path in _session_files(base, source):
        if newest is None or mtime > newest[0]:
            newest = mtime, path
            tied = False
        elif mtime == newest[0]:
            tied = True
    if newest is None:
        raise ValueError(f"no {source} sessions found. Pass a JSONL file path or try --demo")
    if tied:
        raise ValueError(
            f"multiple {source} sessions share the latest timestamp. Pass a JSONL file path"
        )
    return newest[1]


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
        epilog="Start with spancensus --demo. Keep full HTML reports and JSON exports private.",
    )
    source = cli.add_mutually_exclusive_group(required=True)
    source.add_argument("file", nargs="?", help="trace export, or - for stdin")
    source.add_argument(
        "--demo",
        action="store_true",
        help="try a synthetic report offline (default file: spancensus-demo.html)",
    )
    source.add_argument(
        "--latest",
        choices=("codex", "claude"),
        help="search across projects and read one newest session, possibly still in progress",
    )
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
        "--html",
        type=Path,
        metavar="FILE",
        help="write a private HTML report in an existing directory",
    )
    cli.add_argument("--strict", action="store_true", help="fail on any span requiring review")
    cli.add_argument(
        "--tokenizer",
        choices=("bytes", "o200k_base"),
        default="bytes",
        help="estimate tool text at 4 UTF-8 bytes/token or use tiktoken (first use downloads vocabulary)",
    )
    cli.add_argument(
        "--what-if",
        type=_limit,
        metavar="N",
        help="estimate keeping up to N tokens per later copy of the top repeated result",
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
    if cli.demo and (cli.baseline or cli.format not in ("auto", "requests")):
        parser.error("--demo uses synthetic requests and cannot compare real files")
    if cli.latest and cli.format not in ("auto", cli.latest):
        parser.error("--latest and --format must refer to the same agent")
    if cli.max_growth is not None and not cli.baseline:
        parser.error("--max-growth requires --baseline")
    if cli.file == cli.baseline == "-":
        parser.error("stdin can be read only once")
    try:
        if cli.latest:
            cli.file = str(_latest(cli.latest))
            cli.format = cli.latest
        if cli.html:
            for path in (cli.file, cli.baseline):
                if path and path != "-" and cli.html.exists() and cli.html.samefile(path):
                    parser.error("HTML output must differ from the trace inputs")
        baseline = _load(cli.baseline, cli.names, encoding=cli.tokenizer) if cli.baseline else None
        if cli.demo:
            from .demo import requests

            run = load_requests(requests(), names=True, encoding=cli.tokenizer)
        else:
            run = _load(cli.file, cli.names, cli.format, cli.tokenizer)
        report = audit(run, baseline=baseline)
        failures = _gates(cli, report)
        report["failed_gates"] = failures
        if cli.what_if is not None:
            report["what_if"] = plan_replay(report, cli.what_if)
        default_demo = cli.demo and not cli.json and not cli.html and cli.what_if is None
        if default_demo:
            cli.html = Path("spancensus-demo.html")
        if cli.html:
            html = render_html(report, demo=cli.demo)
            try:
                with cli.html.open("x" if default_demo else "w", encoding="utf-8") as output:
                    output.write(html)
            except FileExistsError:
                parser.error(f"{cli.html} already exists. Choose another path with --html")
        if cli.what_if is not None and not cli.json:
            print(render_plan(report))
            if cli.html:
                print(f"Open {cli.html} to inspect the original usage and try another limit.")
        elif cli.demo and not cli.json:
            replay = report["replay"]["summary"]
            print(
                f"Synthetic example · {report['summary']['input']:,} input tokens · "
                f"~{replay['repeat_tokens']:,} from repeated tool results"
            )
            print(f"Open {cli.html} to try the slider or inspect Call 4.")
        elif cli.latest and cli.html and not cli.json:
            summary = report["summary"]
            print(
                f"{cli.latest} · {summary['calls']:,} model call(s) · "
                f"{summary['counted']:,} counted tokens · {summary['review']:,} to review"
            )
            print(f"Open {cli.html} in a browser to inspect this session.")
        else:
            print(json.dumps(report) if cli.json else render_text(report))
        for failure in failures:
            print("Gate failed: " + failure, file=sys.stderr)
        return int(bool(failures))
    except (OSError, ValueError, RecursionError) as exc:
        if cli.latest and isinstance(exc, OSError):
            # Filesystem exceptions can include a discovered project or session name.
            print("spancensus: check session and output paths and permissions", file=sys.stderr)
        else:
            print(f"spancensus: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
