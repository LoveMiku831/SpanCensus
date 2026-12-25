"""Adapters for local agent transcripts. Keep native identifiers out of the ledger."""

import hashlib
import json
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import TextIO

from .detect import Detector, Signals
from .ingest import Span, _number, documents, parse_export
from .replay import Replay, _identity, _wire_items


@dataclass
class Run:
    spans: list[Span]
    source: str
    stats: Counter = field(default_factory=Counter)
    checks: dict[str, dict] = field(default_factory=dict)
    encoding: str = "bytes"
    histories: dict[str, dict] = field(default_factory=dict)
    detection: dict[str, dict] = field(default_factory=dict)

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
        self.signals = Signals()
        self.actions = {}
        self.batches = Counter()
        self.epoch = 0
        self.calls = {}
        mode = {"requests": "observed", "live": "live"}.get(run.source, "inferred")
        self.history = Replay(mode, run.encoding)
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

    def call(self, identity, usage, model=None, dialect=None):
        values = _values(_map(usage), dialect or self.run.source)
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
        self.history.request(self.nodes[-1])
        if identity:
            self.calls[identity] = key, values
        return key

    def tool(self, identity, name, parent, arguments=None, *, batch=None):
        if identity and identity in self.tools:
            return
        label = _label(name, "execute_tool") if self.names else "execute_tool"
        key = self.add("execute_tool", label, parent or self.root)
        if identity:
            self.tools[identity] = key
        self.run.stats["tools"] += 1
        if self.run.source != "live":
            group = parent or batch or key
            self.batches[group] += 1
            self.actions[key] = (self.epoch, group, self.signals.describe(name, arguments), None)

    def result(self, identity, content, error=False):
        if not identity or identity not in self.tools:
            self.tool(identity, None, None)
            self.run.stats["unlinked_results"] += 1
        self.run.stats["results"] += 1
        key = self.tools.get(identity, self.nodes[-1].span_id)
        self.history.result(key, self.nodes[int(key, 16) - 1].name, content)
        epoch, batch, description, signal = self.actions[key]
        # Later snapshots can retain or rewrite an output without re-executing the tool.
        if signal is None:
            self.actions[key] = (
                epoch,
                batch,
                description,
                self.signals.measure(description, content, error),
            )

    def boundary(self):
        self.history.boundary()
        self.epoch += 1

    def commit(self):
        self.run.spans.extend(self.nodes)
        self.run.histories[self.trace] = self.history.export()
        detector = Detector()
        epoch = 0
        # Invocation order is stable even if concurrent tools finish in reverse order.
        for key, (current, batch, _, signal) in self.actions.items():
            if current != epoch:
                detector.boundary()
                epoch = current
            if signal is None:
                signal = self.signals.measure(("other", 0), None)
            signal["parallel"] = self.batches[batch] > 1
            detector.observe(key, signal)
        self.run.detection[self.trace] = detector.export()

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
        for identity, label, args in pending:
            session.tool(identity, label, owner, args, batch=("pending", len(session.calls)))
        pending.clear()

    for row in records:
        kind = row["type"]
        p = _map(row.get("payload", {}))
        sub = p.get("type")
        if kind == "turn_context":
            model = p.get("model")
        elif kind == "compacted":
            session.boundary()
            early.clear()
            stats["compactions"] += 1
            last = _map(p.get("latest_token_usage_record") or {})
            inherited = last.get("thread_token_usage")
            attach(None)
        elif kind == "response_item" and sub in ("function_call", "custom_tool_call"):
            pending.append(
                (_key(p.get("call_id")), p.get("name"), p.get("arguments", p.get("input")))
            )
        elif kind == "response_item" and sub in ("function_call_output", "custom_tool_call_output"):
            identity = _key(p.get("call_id"))
            # Legacy token_count events may follow the tool result of the issuing call.
            if identity and any(k == identity for k, _, _ in pending):
                early.append((identity, p.get("output"), p.get("is_error")))
            else:
                session.result(identity, p.get("output"), p.get("is_error"))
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
        elif kind == "response_item" and sub == "compaction":
            session.boundary()
            early.clear()
        elif kind == "event_msg" and sub in (
            "turn_aborted",
            "thread_rollback",
            "context_compacted",
        ):
            session.boundary()
            early.clear()
            attach(None)
        elif kind == "event_msg" and sub == "task_complete":
            attach(None)
            session.epoch += 1
        if not pending and early:
            for identity, content, error in early:
                session.result(identity, content, error)
            early.clear()
    attach(None)
    for identity, content, error in early:
        session.result(identity, content, error)
    if native and comparable and first is not None:
        session.check([a - b for a, b in zip(previous, first, strict=True)], skip_first=True)


def _cumulative(usage):
    return _number(usage.get("input_tokens")), _number(usage.get("output_tokens"))


def _claude(session: _Session, records: list[dict]):
    totals = []
    seen_results = set()
    previous_uuid = None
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
        if (kind == "system" and row.get("subtype") == "compact_boundary") or row.get(
            "isCompactSummary"
        ):
            session.run.stats["compactions"] += 1
            session.boundary()
        if kind not in {"assistant", "user"}:
            continue
        if previous_uuid and "parentUuid" in row and row["parentUuid"] != previous_uuid:
            session.boundary()
        previous_uuid = row.get("uuid")
        message = _map(row.get("message"))
        owner = None
        if kind == "assistant":
            if message.get("model") == "<synthetic>":
                continue
            identity = _key(message.get("id") or row.get("requestId") or row.get("request_id"))
            owner = session.call(identity, _map(message.get("usage") or {}), message.get("model"))
        content = message.get("content")
        if not isinstance(content, list):
            if kind == "user":
                session.epoch += 1
            continue
        if kind == "user" and any(isinstance(i, dict) and i.get("type") == "text" for i in content):
            session.epoch += 1
        for item in content:
            block = _map(item)
            if kind == "assistant" and block.get("type") == "tool_use":
                session.tool(_key(block.get("id")), block.get("name"), owner, block.get("input"))
            if kind == "user" and block.get("type") == "tool_result":
                session.result(
                    _key(block.get("tool_use_id")), block.get("content"), block.get("is_error")
                )
    if totals:
        session.check([sum(pair[i] for pair in totals) for i in (0, 1)])


def _normalize_usage(raw):
    raw = _map(raw)
    dialect = (
        "claude"
        if any(k in raw for k in ("cache_read_input_tokens", "cache_creation_input_tokens"))
        else "codex"
    )
    usage = dict(raw)
    for current, alias in (
        ("input_tokens", "prompt_tokens"),
        ("output_tokens", "completion_tokens"),
    ):
        if alias in raw:
            if current in raw and raw[alias] != raw[current]:
                raise ValueError("conflicting usage aliases")
            usage[current] = raw[alias]
    for key, legacy, detail, target in (
        (
            "input_tokens_details",
            "prompt_tokens_details",
            "cached_tokens",
            "cached_input_tokens",
        ),
        (
            "output_tokens_details",
            "completion_tokens_details",
            "reasoning_tokens",
            "reasoning_output_tokens",
        ),
    ):
        details = _map(raw.get(key) or raw.get(legacy) or {})
        if detail in details:
            if target in usage and usage[target] != details[detail]:
                raise ValueError("conflicting usage details")
            usage[target] = details[detail]
    return usage, dialect


def load_requests(records: Iterable[dict], *, names: bool = False, encoding: str = "bytes") -> Run:
    """Consume complete request snapshots in order without persisting conversation content."""
    run = Run([], "requests", encoding=encoding)
    seen = {}
    sessions = {}
    for row in records:
        scope = _identity(_map(row).get("session_id"))
        if row.get("type", "request") != "request":
            raise ValueError("expected a request snapshot")
        if scope not in sessions:
            sessions[scope] = _Session(run, len(sessions) + 1, names)
        session = sessions[scope]
        key = (scope, _identity(row.get("request_id")))
        digest = hashlib.sha256(json.dumps(row, sort_keys=True).encode("ascii")).digest()
        if key in seen:
            if seen[key] != digest:
                raise ValueError("conflicting records share a request ID")
            session.run.stats["duplicates"] += 1
            continue
        seen[key] = digest
        for tool, label, content, arguments, error in _wire_items(
            row.get("messages", row.get("input"))
        ):
            session.tool(tool, label, None, arguments, batch=("snapshot", len(session.calls)))
            session.result(tool, content, error)
        usage, dialect = _normalize_usage(row.get("usage"))
        session.call(row["request_id"], usage, row.get("model"), dialect=dialect)
    if not sessions:
        raise ValueError("empty snapshot stream")
    for session in sessions.values():
        session.commit()
    return run


def _detect(records):
    kinds = {_key(row.get("type")) for row in records}
    if "live" in kinds:
        if kinds != {"live"}:
            raise ValueError("mixed live and other formats")
        return "live"
    codex = bool(
        kinds & {"session_meta", "response_item", "event_msg", "token_usage_record", "turn_context"}
    )
    claude = bool(kinds & {"assistant", "user"})
    otlp = any("resourceSpans" in row or "traceId" in row or "spans" in row for row in records)
    requests = "request" in kinds
    if sum((codex, claude, otlp, requests)) > 1:
        raise ValueError("mixed trace formats, split the input before analysis")
    if requests:
        if kinds != {"request"}:
            raise ValueError("every request snapshot must have type request")
        return "requests"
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


def load_run(
    stream: TextIO, *, source: str = "auto", names: bool = False, encoding: str = "bytes"
) -> Run:
    """Read one export. Native sessions get file-local sequential trace and span IDs."""
    records = documents(stream)
    if not records:
        raise ValueError("no spans in input")
    detected = _detect(records)
    if source not in ("auto", detected):
        raise ValueError("file content does not match the requested format")
    if detected == "otlp":
        return Run(parse_export(records, names=names), detected)
    if detected == "requests":
        return load_requests(records, names=names, encoding=encoding)
    if detected == "live":
        from .live import load_live

        return load_live(records)
    run = Run([], detected, encoding=encoding)
    for index, rows in enumerate(_group(records, detected), 1):
        session = _Session(run, index, names)
        if detected == "codex":
            _codex(session, rows)
        else:
            _claude(session, rows)
        if len(session.nodes) > 1:
            session.commit()
    if not run.spans:
        raise ValueError("session contains no model calls or tools")
    return run
