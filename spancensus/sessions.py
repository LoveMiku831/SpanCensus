"""Adapters for local agent transcripts. Keep native identifiers out of the ledger."""

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import TextIO

from .ingest import Span, _number, documents, parse_export


@dataclass
class Run:
    spans: list[Span]
    source: str
    stats: Counter = field(default_factory=Counter)
    checks: dict[str, dict] = field(default_factory=dict)

    def __iter__(self) -> Iterator[Span]:
        return iter(self.spans)


def _id(n: int) -> str:
    return f"{n:016x}"


def _map(value) -> dict:
    if not isinstance(value, dict):
        raise ValueError("expected an object in session record")
    return value


def _key(value) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("invalid session identifier")
    return value


def _optional(data, key):
    return _number(data[key]) if data.get(key) is not None else None


def _label(value, fallback):
    if not isinstance(value, str) or not value:
        return fallback
    return "".join(c if c.isprintable() else " " for c in value[:100])


def _values(usage, source):
    """Codex input is inclusive. Claude reports cache writes and reads separately."""
    inp = _optional(usage, "input_tokens")
    out = _optional(usage, "output_tokens")
    if source == "claude":
        read = _optional(usage, "cache_read_input_tokens")
        write = _optional(usage, "cache_creation_input_tokens")
        if inp is not None:
            inp += (read or 0) + (write or 0)
    else:
        read = _optional(usage, "cached_input_tokens")
        write = _optional(usage, "cache_write_input_tokens")
    return {
        "input": inp,
        "output": out,
        "cache_read": read,
        "cache_write": write,
        "reasoning": _optional(usage, "reasoning_output_tokens"),
        "total": _optional(usage, "total_tokens"),
    }


class _Session:
    def __init__(self, run: Run, index: int, names: bool):
        self.run = run
        self.names = names
        self.trace = f"{index:032x}"
        self.nodes = []
        self.tools = {}
        self.calls = {}
        self.root = self.add("invoke_agent", run.source, None)

    def add(self, operation, name, parent, **usage):
        key = _id(len(self.nodes) + 1)
        node = Span(
            trace_id=self.trace,
            span_id=key,
            parent_id=parent,
            operation=operation,
            name=name,
            start=0,
            end=0,
            **({"input": None, "output": None} | usage),
        )
        self.nodes.append(node)
        return key

    def call(self, identity, usage, model=None):
        values = _values(_map(usage), self.run.source)
        if identity and identity in self.calls:
            previous, before = self.calls[identity]
            if any(before.get(k) != v for k, v in values.items()):
                raise ValueError("one response identity has conflicting usage")
            self.run.stats["duplicates"] += 1
            return previous
        label = _label(model, "chat") if self.names else "chat"
        total = values["total"]
        if total is not None and None not in (values["input"], values["output"]):
            values["conflicting_alias"] = total != values["input"] + values["output"]
        key = self.add("chat", label, self.root, **values)
        if identity:
            self.calls[identity] = key, values
        return key

    def tool(self, identity, name, parent):
        if identity and identity in self.tools:
            return
        label = _label(name, "execute_tool") if self.names else "execute_tool"
        key = self.add("execute_tool", label, parent or self.root)
        if identity:
            self.tools[identity] = key
        self.run.stats["tools"] += 1

    def result(self, identity):
        if not identity or identity not in self.tools:
            self.tool(identity, None, None)
            self.run.stats["unlinked_results"] += 1
        self.run.stats["results"] += 1

    def check(self, expected, *, skip_first=False):
        """Independently reported totals are checks, never new inference spans."""
        calls = [n for n in self.nodes if n.operation == "chat"][int(skip_first) :]
        actual = (sum(n.input or 0 for n in calls), sum(n.output or 0 for n in calls))
        delta = [a - b for a, b in zip(expected, actual, strict=True)]
        self.run.checks[self.trace] = {
            "input_gap": delta[0],
            "output_gap": delta[1],
            "scope": "after_first" if skip_first else "complete",
        }


def _codex(session: _Session, records: list[dict]):
    native = any(r["type"] == "token_usage_record" for r in records)
    stats = session.run.stats
    pending = []
    early = []
    previous = None
    first = None
    comparable = True
    model = None
    inherited = None

    def attach(owner):
        for identity, label in pending:
            session.tool(identity, label, owner)
        pending.clear()

    for row in records:
        kind = row["type"]
        p = _map(row.get("payload", {}))
        sub = p.get("type")
        if kind == "turn_context":
            model = p.get("model")
        elif kind == "compacted":
            stats["compactions"] += 1
            last = _map(p.get("latest_token_usage_record") or {})
            inherited = last.get("thread_token_usage")
            attach(None)
        elif kind == "response_item" and sub in ("function_call", "custom_tool_call"):
            pending.append((_key(p.get("call_id")), p.get("name")))
        elif kind == "response_item" and sub in ("function_call_output", "custom_tool_call_output"):
            identity = _key(p.get("call_id"))
            # Legacy token_count events may follow the tool result of the issuing call.
            if identity and any(k == identity for k, _ in pending):
                early.append(identity)
            else:
                session.result(identity)
        elif kind == "token_usage_record":
            identity = _key(p.get("response_id"))
            usage = _map(p.get("usage") or {})
            total = p.get("thread_token_usage")
            if total:
                current = _cumulative(_map(total))
                if not identity:
                    identity = current
                if first is None:
                    first = current
                    if None not in (
                        usage.get("input_tokens"),
                        usage.get("output_tokens"),
                    ) and current != _cumulative(usage):
                        stats["prior_usage"] += 1
                previous = current
            else:
                comparable = False
            owner = session.call(identity, usage, p.get("model") or model)
            stats["native_records"] += 1
            attach(owner)
        elif kind == "event_msg" and sub == "token_count" and p.get("info"):
            if native:
                stats["ignored_snapshots"] += 1
                continue
            info = _map(p["info"])
            total = info.get("total_token_usage")
            current = _cumulative(_map(total)) if total else None
            if current and (
                previous == current or (inherited and current == _cumulative(inherited))
            ):
                stats["ignored_snapshots"] += 1
                previous = current
                continue
            usage = _map(info.get("last_token_usage") or {})
            if current and previous and not usage:
                delta = [a - b for a, b in zip(current, previous, strict=True)]
                if min(delta) >= 0:
                    usage = dict(zip(("input_tokens", "output_tokens"), delta, strict=True))
            if not usage:
                raise ValueError("a Codex snapshot has no usable per-call counts")
            owner = session.call(None, usage, model)
            stats["legacy_calls"] += 1
            previous = current
            attach(owner)
        elif kind == "event_msg" and sub in ("turn_aborted", "task_complete"):
            attach(None)
        if not pending and early:
            for identity in early:
                session.result(identity)
            early.clear()
    attach(None)
    for identity in early:
        session.result(identity)
    if native and comparable and first is not None:
        session.check([a - b for a, b in zip(previous, first, strict=True)], skip_first=True)


def _cumulative(usage):
    return _number(usage.get("input_tokens")), _number(usage.get("output_tokens"))


def _claude(session: _Session, records: list[dict]):
    totals = []
    seen_results = set()
    for row in records:
        kind = row["type"]
        if kind == "result" and row.get("usage"):
            key = _key(row.get("uuid"))
            if key and key in seen_results:
                continue
            seen_results.add(key)
            values = _values(_map(row["usage"]), "claude")
            if None not in (values["input"], values["output"]):
                totals.append((values["input"], values["output"]))
            continue
        if kind == "system" and row.get("subtype") == "compact_boundary":
            session.run.stats["compactions"] += 1
        if kind not in {"assistant", "user"}:
            continue
        message = _map(row.get("message"))
        owner = None
        if kind == "assistant":
            if message.get("model") == "<synthetic>":
                continue
            identity = _key(message.get("id") or row.get("requestId") or row.get("request_id"))
            owner = session.call(identity, _map(message.get("usage") or {}), message.get("model"))
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for item in content:
            block = _map(item)
            if kind == "assistant" and block.get("type") == "tool_use":
                session.tool(_key(block.get("id")), block.get("name"), owner)
            if kind == "user" and block.get("type") == "tool_result":
                session.result(_key(block.get("tool_use_id")))
    if totals:
        session.check([sum(pair[i] for pair in totals) for i in (0, 1)])


def _detect(records):
    kinds = {_key(row.get("type")) for row in records}
    codex = bool(
        kinds & {"session_meta", "response_item", "event_msg", "token_usage_record", "turn_context"}
    )
    claude = bool(kinds & {"assistant", "user"})
    otlp = any("resourceSpans" in row or "traceId" in row or "spans" in row for row in records)
    if sum((codex, claude, otlp)) > 1:
        raise ValueError("mixed trace formats, split the input before analysis")
    if codex:
        return "codex"
    if claude:
        return "claude"
    return "otlp"


def _group(records, source):
    groups = {}
    current = ""
    for row in records:
        if not isinstance(row.get("type"), str):
            raise ValueError("invalid session record")
        if source == "codex":
            if row["type"] == "session_meta":
                data = _map(row.get("payload"))
                current = _key(data.get("id") or data.get("session_id"))
            scope = (current, "")
        else:
            current = _key(row.get("sessionId") or row.get("session_id") or current)
            scope = (current, _key(row.get("agentId") or row.get("parent_tool_use_id")))
        groups.setdefault(scope, []).append(row)
    return groups.values()


def load_run(stream: TextIO, *, source: str = "auto", names: bool = False) -> Run:
    """Read one export. Native sessions get file-local sequential trace and span IDs."""
    records = documents(stream)
    if not records:
        raise ValueError("no spans in input")
    detected = _detect(records)
    if source not in ("auto", detected):
        raise ValueError("file content does not match the requested format")
    if detected == "otlp":
        return Run(parse_export(records, names=names), detected)
    run = Run([], detected)
    for index, rows in enumerate(_group(records, detected), 1):
        session = _Session(run, index, names)
        if detected == "codex":
            _codex(session, rows)
        else:
            _claude(session, rows)
        if len(session.nodes) > 1:
            run.spans.extend(session.nodes)
    if not run.spans:
        raise ValueError("session contains no model calls or tools")
    return run
