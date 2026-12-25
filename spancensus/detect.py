"""Conservative, session-local diagnostics for completed tool invocations."""

import hmac
import json
import re
import secrets
from collections import Counter, deque

from .replay import _parts

RULES = ("repeated_read", "empty_search", "repeated_empty_search", "search_streak", "loop")
READ = {"read", "read_file", "readfile", "read_text_file", "file_read"}
SEARCH = {
    "grep",
    "glob",
    "search",
    "search_files",
    "search_code",
    "code_search",
    "find_files",
    "web_search",
    "websearch",
    "grep_search",
    "search_file",
    "search_dir",
}
LOOKUP = {"list_files", "list_directory", "list_dir", "lookup", "get_file_info", "ls"}
ELIGIBLE = ("read", "search", "lookup")
_NEGATIVE = re.compile(
    r"(?:no (?:files|matches|results|hits)(?: found)?|0 (?:matches|files|results|hits))[.!]?", re.I
)
_FAILURE = re.compile(
    r"^(?:error[: ]|tool (?:failed|error)|timeout\b|timed out\b|permission denied\b|"
    r"file (?:does not exist|not found)\b|(?:request )?cancel(?:l)?ed\b|exit code [1-9])",
    re.I,
)


def _classify(name, args):
    short = name.lower().rsplit("__", 1)[-1].rsplit(".", 1)[-1]

    def has(*keys):
        return any(isinstance(args.get(k), str) and args[k].strip() for k in keys)

    if short in READ and has(
        "path", "file_path", "filepath", "file", "filename", "filePath", "uri"
    ):
        return "read"
    if short in SEARCH and has("pattern", "query", "q", "term", "regex", "glob", "search_term"):
        return "search"
    if short in LOOKUP:
        return "lookup"
    if short in ("bash", "shell", "shell_command", "exec_command"):
        cmd = args.get("command", args.get("cmd"))
        # No evaluation, interpolation, pipelines or command chains.
        if isinstance(cmd, str) and not re.search(r"[\r\n;&<>$\x60]", cmd):
            # Permit alternatives inside a quoted search pattern, never a shell pipeline.
            unquoted = re.sub(r"'[^']*'|\"[^\"]*\"", "", cmd)
            if any(c in unquoted for c in ("|", "'", '"')):
                return "other"
            head, _, tail = cmd.strip().partition(" ")
            if tail.strip() and head.lower() in ("cat", "get-content"):
                return "read"
            if tail.strip() and head.lower() in ("grep", "rg", "select-string"):
                return "search"
    return "other"


def _outcome(parts):
    text = "\n".join(parts).strip()
    if _FAILURE.match(text):
        return "error"
    if _NEGATIVE.fullmatch(text):
        return "empty"
    if text.startswith(("{", "[")):
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            return "text"
        if isinstance(data, dict):
            if data.get("error") or data.get("is_error") or data.get("success") is False:
                return "error"
            if any(data.get(key) == [] for key in ("results", "matches", "hits", "files")) and not (
                any(
                    data.get(k)
                    for k in ("results", "matches", "hits", "files", "count", "total", "next")
                )
            ):
                return "empty"
        if data == []:
            return "empty"
    return "text"


# Accept a single literal call to the Codex command tool. Never run captured code.
_WRAPPED = re.compile(
    r'\s*text\(\s*await\s+tools\.exec_command\(\s*\{\s*"?cmd"?\s*:\s*'
    r"""(?P<cmd>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')"""
    r"""(?:\s*,\s*"?(?:workdir|max_output_tokens|yield_time_ms)"?\s*:\s*(?:"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|\d+))*"""
    r"\s*,?\s*\}\s*\)\s*\)\s*;?\s*"
)
_HEADER = re.compile(r"^Script completed\s+Wall time:? [0-9.]+ seconds\s+Output:\s*")


def _unwrap(content):
    parts, partial = _parts(content)
    if partial or not parts or not _HEADER.match(parts[0]):
        return None
    try:
        envelope = json.loads(_HEADER.sub("", "".join(parts), count=1))
    except (ValueError, RecursionError):
        return None
    if not isinstance(envelope, dict) or not isinstance(envelope.get("output"), str):
        return None
    output = envelope["output"]
    if envelope.get("session_id") or "output truncated" in output[:128].lower():
        return None
    status = envelope.get("exit_code")
    return output if type(status) is int and status == 0 else None


class Signals:
    """Discard names, raw arguments and outputs. Retain keyed tags only until session end."""

    def __init__(self):
        self.key = secrets.token_bytes(32)
        self.operations = {}
        self.outcomes = {}

    def _index(self, table, obj):
        value = json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)
        tag = hmac.digest(self.key, value.encode(), "sha256")
        return table.setdefault(tag, len(table) + 1)

    def describe(self, name, arguments):
        if isinstance(name, str) and name:
            try:
                if name in ("exec", "functions.exec") and isinstance(arguments, str):
                    match = _WRAPPED.fullmatch(arguments)
                    if match:
                        literal = match["cmd"]
                        cmd = json.loads(literal) if literal.startswith('"') else literal[1:-1]
                        kind = _classify("exec_command", {"cmd": cmd})
                        if kind in ELIGIBLE:
                            return "wrapped_" + kind, self._index(
                                self.operations, [name, arguments]
                            )
                args = json.loads(arguments) if isinstance(arguments, str) else arguments
                if isinstance(args, dict):
                    kind = _classify(name, args)
                    if kind in ELIGIBLE:
                        return kind, self._index(self.operations, [name, args])
            except (ValueError, TypeError, RecursionError):
                pass
        return "other", 0

    def measure(self, description, content, error=False, parallel=False):
        kind, op = description
        if kind.startswith("wrapped_"):
            kind = kind.removeprefix("wrapped_")
            content = _unwrap(content)
        outcome = 0
        empty = False
        if error:
            kind = "error"
        elif kind in ELIGIBLE:
            parts, partial = _parts(content)
            status = _outcome(parts) if not partial else "other"
            if status in ("error", "other") or not any(p.strip() for p in parts):
                kind = status if status in ("error", "other") else "other"
            else:
                empty = kind == "search" and status == "empty"
                outcome = self._index(self.outcomes, parts)
        return dict(
            kind=kind,
            operation=op if outcome else 0,
            outcome=outcome,
            empty=empty,
            parallel=bool(parallel),
        )


def validate_signal(signal):
    if not isinstance(signal, dict) or set(signal) != {
        "kind",
        "operation",
        "outcome",
        "empty",
        "parallel",
    }:
        raise ValueError("invalid tool signal")
    kind = signal["kind"]
    if (
        kind not in (*ELIGIBLE, "other", "error")
        or type(signal["empty"]) is not bool
        or type(signal["parallel"]) is not bool
        or (signal["empty"] and kind != "search")
    ):
        raise ValueError("invalid tool category")
    for n in (signal["operation"], signal["outcome"]):
        if type(n) is not int or not 0 <= n <= 2**53 - 1 or bool(n) != (kind in ELIGIBLE):
            raise ValueError("invalid tool ordinal")


class Detector:
    """Maintain a bounded suffix for periodic calls. Never mix histories or batches."""

    def __init__(self):
        self.recent = {}
        self.reads = {}
        self.misses = 0
        self.streak = None
        self.window = deque(maxlen=18)
        self.active = None
        self.findings = []
        self.counts = Counter(
            dict.fromkeys(
                (
                    *RULES,
                    *ELIGIBLE,
                    "other",
                    "error",
                    "parallel",
                    "revisit",
                    "serial",
                    "serial_search",
                ),
                0,
            )
        )

    def boundary(self, *, keep_reads=False):
        if not keep_reads:
            self.reads.clear()
        self.misses = 0
        self.recent.clear()
        self.window.clear()
        self.active = None

    def observe(self, tool, signal):
        validate_signal(signal)
        kind = signal["kind"]
        self.counts[kind] += 1
        self.counts["parallel"] += int(signal["parallel"])
        if kind not in ELIGIBLE:
            self.boundary(keep_reads=True)
            return []
        op = (kind, signal["operation"])
        outcome = signal["outcome"]
        previous = self.recent.get(op)
        alerts = []
        if kind == "read":
            # A match across a possible write is useful evidence but should never trip a budget.
            earlier = self.reads.get(op)
            if earlier and earlier[1] == outcome:
                rule = "repeated_read" if previous else "revisit"
                alerts.append(rule)
                self.findings.append(dict(kind=rule, tool=tool, previous=earlier[0]))
            self.reads[op] = (tool, outcome)
        if signal["empty"]:
            alerts.append("empty_search")
            repeated = bool(previous and previous[2])
            if repeated:
                alerts.append("repeated_empty_search")
            self.findings.append(
                dict(kind="empty_search", tool=tool, previous=previous[0] if repeated else None)
            )
        if signal["empty"] and not signal["parallel"]:
            if self.misses == 0:
                self.streak = dict(kind="search_streak", first=tool)
            self.misses += 1
            self.streak.update(tool=tool, length=self.misses)
            if self.misses == 3:
                alerts.append("search_streak")
                self.findings.append(self.streak)
        else:
            self.misses = 0
        self.recent[op] = (tool, outcome, signal["empty"])
        if signal["parallel"]:
            self.window.clear()
            self.active = None
        else:
            self.counts["serial"] += 1
            self.counts["serial_search"] += int(kind == "search")
            self.window.append((tool, op, outcome))
            if self._cycle():
                alerts.append("loop")
        self.counts.update(alerts)
        return alerts

    def _cycle(self):
        sequence = [(op, outcome) for _, op, outcome in self.window]
        for p in range(1, len(sequence) // 3 + 1):
            if sequence[-3 * p :] != sequence[-p:] * 3:
                continue
            if self.active and self.active["period"] == p:
                self.active["length"] += 1
                self.active["tool"] = self.window[-1][0]
                self.active["cycles"] = self.active["length"] // p
                return False
            self.active = dict(
                kind="loop",
                first=self.window[-3 * p][0],
                tool=self.window[-1][0],
                period=p,
                length=3 * p,
                cycles=3,
                pattern=[self.window[i][0] for i in range(-3 * p, -2 * p)],
            )
            self.findings.append(self.active)
            return True
        self.active = None
        return False

    def export(self):
        return dict(summary=dict(self.counts), findings=self.findings)
