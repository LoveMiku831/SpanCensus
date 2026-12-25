"""Measure repeated tool text separately from the additive usage ledger."""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache


@lru_cache(maxsize=2)
def tokenizer(name: str) -> Callable[[str], int]:
    if name == "bytes":
        return lambda s: (len(s.encode("utf-8")) + 3) // 4
    if name != "o200k_base":
        raise ValueError("unsupported tokenizer")
    try:
        import tiktoken
    except ImportError:
        raise ValueError("install the tokenizer extra to use o200k_base") from None
    try:
        encoding = tiktoken.get_encoding(name)
    except Exception:
        raise ValueError("o200k_base unavailable. Pre-cache the tiktoken vocabulary.") from None
    return lambda s: len(encoding.encode_ordinary(s))


def _parts(value):
    """Keep text blocks separate, excluding embedded images and transport metadata."""
    if isinstance(value, str):
        return [value], False
    if isinstance(value, list):
        texts = []
        unsupported = False
        for block in value:
            if (
                isinstance(block, dict)
                and block.get("type") in ("input_text", "text", "output_text")
                and isinstance(block.get("text"), str)
            ):
                texts.append(block["text"])
            else:
                unsupported = True
        return texts, unsupported
    return [], True


@dataclass(slots=True)
class _Result:
    tool: str
    name: str
    size: int
    text_bytes: int
    ranges: list[list[int]] = field(default_factory=list)
    repeats: int = 0
    version: int | None = None

    def include(self, n):
        if not self.ranges:
            self.ranges.append([n, n])
            return False
        if self.ranges[-1][1] == n:
            raise ValueError("duplicate tool result in one input")
        if self.ranges[-1][1] + 1 == n:
            self.ranges[-1][1] = n
        else:
            self.ranges.append([n, n])
        self.repeats += 1
        return True

    def export(self):
        return dict(
            **({"version": self.version} if self.version is not None else {}),
            tool=self.tool,
            name=self.name,
            tokens=self.size,
            bytes=self.text_bytes,
            ranges=self.ranges,
            repeat_calls=self.repeats,
            repeat_tokens=self.size * self.repeats,
        )


class Replay:
    """One independent history per trace. Never place payloads or their digests in reports."""

    def __init__(self, mode: str, encoding: str):
        self.mode = mode
        self.encoding = encoding
        self.count = None if mode == "live" else tokenizer(encoding)
        self.results = {}
        self.active = {}
        self.pending = {}
        self.requests = []
        self.resets = 0
        self.partial = 0
        self.unsupported = 0
        self.excluded = 0
        self.revisions = 0
        self.last_input = None
        self.seen = set()

    def boundary(self):
        self.resets += 1
        self.active.clear()
        self.pending.clear()
        self.last_input = None

    def result(self, tool, name, content):
        parts, partial = _parts(content)
        if not any(parts):
            self.unsupported += int(partial)
            self.active.pop(tool, None)
            self.pending.pop(tool, None)
            return
        self.partial += int(partial)
        digest = hashlib.sha256()
        size = 0
        for text in parts:
            raw = text.encode("utf-8")
            size += len(raw)
            digest.update(len(raw).to_bytes(8, "big"))
            digest.update(raw)
        self.measured(tool, name, digest.digest(), size, lambda: sum(self.count(t) for t in parts))

    def measured(self, tool, name, version, size, count):
        """Share the replay ledger with captures that only retain local version numbers."""
        key = (tool, version)
        if key not in self.results:
            if tool in self.seen:
                self.revisions += 1
            self.seen.add(tool)
            item = _Result(tool, name, count(), size)
            if self.mode == "live":
                item.version = version
            self.results[key] = item
        if tool in self.pending and self.mode != "inferred":
            raise ValueError("multiple results for one tool ID within a request")
        self.pending[tool] = self.results[key]

    def request(self, node):
        n = len(self.requests) + 1
        inp = node.input
        if self.mode == "inferred":
            # A shrinking context can indicate an unmarked trim. Keep fresh results only.
            if self.last_input is not None and inp is not None and inp < self.last_input:
                self.active.clear()
                self.resets += 1
            self.active.update(self.pending)
            present = list(self.active.values())
        else:
            present = list(self.pending.values())
        self.pending.clear()
        self.last_input = inp
        if (inp is None and self.mode != "live") or (
            inp is not None and sum(item.size for item in present) > inp
        ):
            # Do not allocate an impossible amount or cherry-pick a result to exclude.
            self.excluded += 1
            self.active.clear()
            present = []
        first = repeated = 0
        for item in present:
            if item.include(n):
                repeated += item.size
            else:
                first += item.size
        # Intersect a subset of size R with a cache of size C in an input of size I.
        read = node.cache_read
        known = read is not None and inp is not None and read <= inp
        self.requests.append(
            dict(
                number=n,
                span=node.span_id,
                first_tokens=first,
                repeat_tokens=repeated,
                uncached_min=max(0, repeated - read) if known else 0,
                uncached_max=min(repeated, inp - read) if known else repeated,
                input=inp,
                cache_read=read,
            )
        )

    def export(self):
        items = sorted(
            (r.export() for r in self.results.values()), key=lambda r: -r["repeat_tokens"]
        )
        metrics = {
            k: sum(x[k] for x in self.requests)
            for k in ("first_tokens", "repeat_tokens", "uncached_min", "uncached_max")
        }
        metrics.update(
            results=len(items),
            repeated_results=sum(r["repeat_calls"] > 0 for r in items),
            repeat_appearances=sum(r["repeat_calls"] for r in items),
            excluded_calls=self.excluded,
            partial_results=self.partial,
            unsupported_results=self.unsupported,
            resets=self.resets,
            revisions=self.revisions,
        )
        return dict(summary=metrics, results=items, requests=self.requests)


def summarize(histories, source, encoding):
    totals = {}
    for history in histories.values():
        for key, value in history["summary"].items():
            totals[key] = totals.get(key, 0) + value
    return {
        "mode": "observed" if source in ("requests", "live") else "inferred",
        "tokenizer": encoding,
        "summary": totals,
        "traces": histories,
    }


def _wire_items(messages):
    """OpenAI Chat/Responses and Anthropic text tool-result blocks in request order."""
    if not isinstance(messages, list) or not messages:
        raise ValueError("each request needs a complete messages or input array")
    names = {}
    arguments = {}
    for msg in messages:
        if not isinstance(msg, dict):
            raise ValueError("invalid request message")
        if msg.get("role") not in ("user", "assistant", "system", "developer", "tool") and msg.get(
            "type"
        ) not in ("function_call", "function_call_output", "reasoning"):
            raise ValueError("unrecognized request message")
        blocks = msg.get("content")
        calls = msg.get("tool_calls") or []
        if not isinstance(calls, list):
            raise ValueError("invalid tool calls")
        for call in calls:
            if not isinstance(call, dict) or not isinstance(call.get("function"), dict):
                raise ValueError("invalid tool call")
            key = _identity(call.get("id"))
            names[key] = call["function"].get("name")
            arguments[key] = call["function"].get("arguments")
        if msg.get("role") == "tool":
            key = _identity(msg.get("tool_call_id"))
            yield (
                key,
                msg.get("name") or names.get(key),
                blocks,
                arguments.get(key),
                msg.get("is_error"),
            )
        elif msg.get("type") == "function_call":
            key = _identity(msg.get("call_id"))
            names[key] = msg.get("name")
            arguments[key] = msg.get("arguments")
        elif msg.get("type") == "function_call_output":
            key = _identity(msg.get("call_id"))
            yield (
                key,
                names.get(key),
                msg.get("output"),
                arguments.get(key),
                msg.get("status") in ("failed", "incomplete"),
            )
        elif isinstance(blocks, list):
            for block in blocks:
                if not isinstance(block, dict):
                    raise ValueError("invalid request block")
                if block.get("type") == "tool_use":
                    key = _identity(block.get("id"))
                    names[key] = block.get("name")
                    arguments[key] = block.get("input")
                elif block.get("type") == "tool_result":
                    key = _identity(block.get("tool_use_id"))
                    yield (
                        key,
                        names.get(key),
                        block.get("content"),
                        arguments.get(key),
                        block.get("is_error"),
                    )


def _identity(key):
    if not isinstance(key, str) or not key.strip():
        raise ValueError("a nonempty request or tool ID is required")
    return key
