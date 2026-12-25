"""Incremental, body-free observation of one stream of complete model inputs."""

import hmac
import json
import secrets
import threading
from contextlib import AbstractContextManager
from pathlib import Path
from time import monotonic_ns

from .detect import Detector, Signals
from .replay import _identity, _parts, _wire_items, tokenizer
from .sessions import Run, _normalize_usage, _Session, _values

_FIELDS = {
    "input": "input_tokens",
    "output": "output_tokens",
    "cache_read": "cached_input_tokens",
    "cache_write": "cache_write_input_tokens",
    "reasoning": "reasoning_output_tokens",
    "total": "total_tokens",
}


def _integer(n, minimum=0):
    if type(n) is not int or not minimum <= n <= 2**53 - 1:
        raise ValueError("invalid live counter")
    return n


def _changes(previous, seen, recent, items):
    current = {i["tool"]: i["version"] for i in items}
    moves = []
    for tool, version in previous.items():
        if tool not in current:
            moves.append(["omitted", tool, version])
    for tool, version in current.items():
        if recent.get(tool, 1) != version:
            moves.append(["revised", tool, version])
        recent[tool] = version
        if previous.get(tool) == version:
            action = "repeat"
        elif (tool, version) in seen:
            action = "returned"
        else:
            action = "first"
        moves.append([action, tool, version])
        seen.add((tool, version))
    return current, moves


class LiveTracker(AbstractContextManager):
    """Use one tracker per linear conversation. Methods serialize in observation order.

    The callback gets a detached metadata event after the optional JSONL write and flush.
    Callback and I/O errors propagate. Never pass partial or server-managed histories.
    """

    def __init__(self, path=None, *, encoding="bytes", on_event=None):
        self._count = tokenizer(encoding)
        if path is None and on_event is None:
            raise ValueError("provide a capture path or event callback")
        self._lock = threading.RLock()
        self._key = secrets.token_bytes(32)
        self._tools = {}
        self._signals = Signals()
        self._detector = Detector()
        self._previous = {}
        self._seen = set()
        self._recent = {}
        self._number = self._seq = 0
        self._pending = set()
        self._start = monotonic_ns()
        self._last_us = -1
        self._closed = False
        self._callback = on_event
        self._file = Path(path).open("x", encoding="utf-8") if path is not None else None
        try:
            self._emit("start", schema=2, tokenizer=encoding)
        except BaseException:
            self._dispose()
            raise

    def _emit(self, event, **data):
        self._last_us = max(self._last_us + 1, (monotonic_ns() - self._start) // 1000)
        row = dict(
            type="live",
            event=event,
            seq=self._seq,
            us=self._last_us,
            **data,
        )
        self._seq += 1
        if event == "request":
            self._previous, row["moves"] = _changes(
                self._previous, self._seen, self._recent, row["items"]
            )
        encoded = json.dumps(row, separators=(",", ":"))
        if self._file:
            self._file.write(encoded + "\n")
            self._file.flush()
        if self._callback:
            self._callback(json.loads(encoded))

    def _check(self):
        if self._closed:
            raise ValueError("tracker is closed")

    def _tag(self, identity):
        return hmac.digest(self._key, _identity(identity).encode(), "sha256")

    def _measure(self, tag, content):
        parts, partial = _parts(content)
        mac = hmac.new(self._key, bytes([partial]), "sha256")
        size = 0
        for part in parts:
            raw = part.encode("utf-8")
            size += len(raw)
            mac.update(len(raw).to_bytes(8, "big"))
            mac.update(raw)
        tool, versions = self._tools.setdefault(tag, (len(self._tools) + 1, {}))
        digest = mac.digest()
        if digest not in versions:
            versions[digest] = dict(
                tool=tool,
                version=len(versions) + 1,
                bytes=size,
                tokens=sum(self._count(p) for p in parts),
                partial=partial,
            )
        return versions[digest]

    def produced(
        self, tool_id, content, *, name=None, arguments=None, is_error=False, parallel=False
    ):
        """Call once on completion, before any filtering or insertion into model inputs."""
        with self._lock:
            self._check()
            tag = self._tag(tool_id)
            if tag in self._tools:
                raise ValueError("tool ID already produced or observed")
            item = self._measure(tag, content)
            signature = self._signals.describe(name, arguments)
            signal = self._signals.measure(signature, content, is_error, parallel)
            alerts = self._detector.observe(item["tool"], signal)
            self._emit("produced", item=item, signal=signal, alerts=alerts)
            return item["tool"]

    def boundary(self):
        """Reset pattern matching between tasks without erasing observed context."""
        with self._lock:
            self._check()
            self._detector.boundary()
            self._emit("boundary")

    def request(self, body):
        """Observe a full outbound JSON body. Return a local ticket for finish()."""
        with self._lock:
            self._check()
            if (
                not isinstance(body, dict)
                or any(
                    body.get(key) is not None for key in ("previous_response_id", "conversation")
                )
                or ("messages" in body) == ("input" in body)
            ):
                raise ValueError("a complete, client-managed request is required")
            entries = [
                (self._tag(k), name, v, args, error)
                for k, name, v, args, error in _wire_items(body.get("messages", body.get("input")))
            ]
            if len({e[0] for e in entries}) != len(entries):
                raise ValueError("duplicate tool ID in request")
            new = [e for e in entries if e[0] not in self._tools]
            items = [self._measure(k, v) for k, _, v, _, _ in entries]
            observations = []
            for tag, name, content, args, error in new:
                tool = self._tools[tag][0]
                signal = self._signals.measure(
                    self._signals.describe(name, args), content, error, len(new) > 1
                )
                observations.append(
                    dict(tool=tool, signal=signal, alerts=self._detector.observe(tool, signal))
                )
            self._number += 1
            ticket = self._number
            self._pending.add(ticket)
            self._emit("request", number=ticket, items=items, observations=observations)
            return ticket

    def finish(self, ticket, usage):
        """Attach only numeric usage. Completions may arrive out of order."""
        with self._lock:
            self._check()
            if _integer(ticket, 1) not in self._pending:
                raise ValueError("unknown or completed request")
            raw, dialect = _normalize_usage(usage)
            counts = _values(raw, dialect)
            values = {_FIELDS[k]: _integer(v) for k, v in counts.items() if v is not None}
            if not values:
                raise ValueError("no usage counters")
            self._pending.remove(ticket)
            self._emit("usage", number=ticket, counts=values)

    def httpx_request(self, request):
        """HTTPX sync hook for buffered JSON on a dedicated model client."""
        if request.method != "POST" or not request.url.path.rstrip("/").endswith(
            ("/chat/completions", "/responses", "/messages")
        ):
            return
        try:
            body = json.loads(request.content)
        except (ValueError, RuntimeError):
            raise ValueError("expected buffered model request JSON") from None
        request.extensions["spancensus"] = self.request(body)

    async def async_httpx_request(self, request):
        self.httpx_request(request)

    def _dispose(self):
        self._closed = True
        self._key = b""
        self._tools.clear()
        self._signals = None
        if self._file:
            self._file.close()

    def close(self):
        with self._lock:
            if not self._closed:
                try:
                    self._emit("end")
                finally:
                    self._dispose()

    def __exit__(self, *exc):
        self.close()


def _shape(obj, fields):
    if not isinstance(obj, dict) or set(obj) != set(fields.split()):
        raise ValueError("unexpected live fields")


def _validate(records):
    """Validate a single recording (possibly still running) before using any field."""
    fields = {
        "start": "schema tokenizer",
        "produced": "item",
        "request": "number items moves",
        "usage": "number counts",
        "end": "",
    }
    previous, seen, recent, versions, usage = {}, set(), {}, {}, {}
    clock = n = 0
    for seq, row in enumerate(records):
        event = row.get("event")
        if not isinstance(event, str) or event not in fields or row.get("type") != "live":
            raise ValueError("unknown live event")
        _shape(row, "type event seq us " + fields[event])
        clock = _integer(row["us"], clock)
        if _integer(row["seq"]) != seq or (event == "start") != (seq == 0):
            raise ValueError("live capture out of order")
        if event == "start":
            if _integer(row["schema"]) not in (1, 2) or row["tokenizer"] not in (
                "bytes",
                "o200k_base",
            ):
                raise ValueError("unknown live schema or tokenizer")
            if row["schema"] == 2:
                fields["produced"] = "item signal alerts"
                fields["request"] = "number items moves observations"
                fields["boundary"] = ""
        elif event == "boundary":
            continue
        elif event == "end":
            if seq != len(records) - 1:
                raise ValueError("data after live capture end")
        elif event == "usage":
            ticket, counts = _integer(row["number"], 1), row["counts"]
            if (
                ticket > n
                or ticket in usage
                or not isinstance(counts, dict)
                or not counts
                or set(counts).difference(_FIELDS.values())
            ):
                raise ValueError("invalid live usage")
            usage[ticket] = {k: _integer(v) for k, v in counts.items()}
        else:
            items = [row["item"]] if event == "produced" else row["items"]
            if not isinstance(items, list):
                raise ValueError("invalid live results")
            unique = set()
            for i in items:
                _shape(i, "tool version tokens bytes partial")
                tool, v = _integer(i["tool"], 1), _integer(i["version"], 1)
                size, tokens = _integer(i["bytes"]), _integer(i["tokens"])
                if type(i["partial"]) is not bool or tokens > size or bool(size) != bool(tokens):
                    raise ValueError("invalid live measurement")
                if (
                    tool in unique
                    or tool > len(versions) + 1
                    or event == "produced"
                    and tool in versions
                ):
                    raise ValueError("invalid live tool ordinal")
                unique.add(tool)
                known = versions.setdefault(tool, {})
                if v > len(known) + 1 or known.setdefault(v, i) != i:
                    raise ValueError("inconsistent live version")
            if event == "request":
                n += 1
                previous, moves = _changes(previous, seen, recent, items)
                if _integer(row["number"]) != n or row["moves"] != moves:
                    raise ValueError("invalid live transitions")
    return usage


def load_live(records):
    usage = _validate(records)
    run = Run([], "live", encoding=records[0]["tokenizer"])
    session = _Session(run, 1, False)
    history = session.history
    detector = Detector()
    versions = {}
    transitions = []
    closed = records[-1]["event"] == "end"
    run.stats["open_capture"] = int(not closed)

    def register(item):
        ordinal, version = item["tool"], item["version"]
        session.tool(ordinal, None, None)
        key = session.tools[ordinal]
        return versions.setdefault(
            (ordinal, version),
            dict(
                tool=key,
                version=version,
                bytes=item["bytes"],
                tokens=item["tokens"],
                partial=item["partial"],
                produced_us=None,
                first=None,
                last=None,
                appearances=0,
            ),
        )

    for row in records:
        if row["event"] == "boundary":
            detector.boundary()
        elif row["event"] == "produced":
            data = register(row["item"])
            data["produced_us"] = row["us"]
            if "signal" in row:
                alerts = detector.observe(data["tool"], row["signal"])
                if row["alerts"] != alerts:
                    raise ValueError("inconsistent live alerts")
            run.stats["results"] += 1
        elif row["event"] == "request":
            number = row["number"]
            fresh = [i["tool"] for i in row["items"] if i["tool"] not in session.tools]
            for item in row["items"]:
                data = register(item)
                data["appearances"] += 1
                data["first"] = data["first"] or number
                data["last"] = number
                if item["bytes"]:
                    history.partial += int(item["partial"])
                    history.measured(
                        data["tool"],
                        "execute_tool",
                        data["version"],
                        data["bytes"],
                        lambda item=item: item["tokens"],
                    )
                else:
                    history.unsupported += int(item["partial"])
            if "observations" in row:
                observations = row["observations"]
                if not isinstance(observations, list) or len(observations) != len(fresh):
                    raise ValueError("invalid observation count")
                for ordinal, entry in zip(fresh, observations, strict=True):
                    _shape(entry, "tool signal alerts")
                    if _integer(entry["tool"], 1) != ordinal or entry["alerts"] != detector.observe(
                        session.tools[ordinal], entry["signal"]
                    ):
                        raise ValueError("inconsistent tool observation")
            moves = []
            for kind, ordinal, version in row["moves"]:
                tool = session.tools[ordinal]
                moves.append([kind, tool, version])
            key = session.call(number, usage.get(number, {}))
            history.requests[-1]["us"] = row["us"]
            transitions.append(dict(number=number, span=key, us=row["us"], moves=moves))
    if len(session.nodes) == 1:
        raise ValueError("no tools or requests in live capture")
    run.spans.extend(session.nodes)
    result = history.export()
    result["lifecycle"] = dict(
        closed=closed,
        requests=transitions,
        versions=list(versions.values()),
        pending_usage=len(transitions) - len(usage),
        unseen=sum(v["first"] is None for v in versions.values()),
    )
    run.histories[session.trace] = result
    if records[0]["schema"] == 2:
        run.detection[session.trace] = detector.export()
    return run
