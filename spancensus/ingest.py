"""Read OTLP JSON and metadata-only JSONL. Never retain unrestricted attributes."""

import hashlib
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, TextIO

INFERENCE = {"chat", "generate_content", "text_completion", "realtime_inference", "embeddings"}
WRAPPERS = {"invoke_agent", "invoke_workflow", "chain"}
OPERATIONS = INFERENCE | WRAPPERS | {"execute_tool", "fetch_response", "step"}
KIND_MAP = {
    "LLM": "chat",
    "AGENT": "invoke_agent",
    "CHAIN": "chain",
    "TOOL": "execute_tool",
    "EMBEDDING": "embeddings",
}
# First matching dialect wins. A span exposing two aliases never gets two charges.
KEYS = {
    "total": ("llm.token_count.total", "gen_ai.usage.total_tokens"),
    "input": ("gen_ai.usage.input_tokens", "llm.token_count.prompt", "gen_ai.usage.prompt_tokens"),
    "output": (
        "gen_ai.usage.output_tokens",
        "llm.token_count.completion",
        "gen_ai.usage.completion_tokens",
    ),
    "cache_read": (
        "gen_ai.usage.cache_read.input_tokens",
        "llm.token_count.prompt_details.cache_read",
        "llm.token_count.prompt_details.cache_input",
        "gen_ai.usage.details.cache_read_tokens",
    ),
    "cache_write": (
        "gen_ai.usage.cache_creation.input_tokens",
        "llm.token_count.prompt_details.cache_write",
        "gen_ai.usage.details.cache_write_tokens",
    ),
    "reasoning": (
        "gen_ai.usage.reasoning.output_tokens",
        "llm.token_count.completion_details.reasoning",
        "gen_ai.usage.details.reasoning_tokens",
    ),
}
AGGREGATE = ("gen_ai.aggregated_usage.input_tokens", "gen_ai.aggregated_usage.output_tokens")


@dataclass(frozen=True, slots=True)
class Span:
    trace_id: str
    span_id: str
    parent_id: str | None
    operation: str
    name: str
    start: int
    end: int
    input: int | None
    output: int | None
    total: int | None = None
    cache_read: int | None = None
    cache_write: int | None = None
    reasoning: int | None = None
    response_key: str | None = None
    aggregate: bool = False
    conflicting_alias: bool = False

    @property
    def pair(self) -> tuple[int, int]:
        return self.input or 0, self.output or 0

    @property
    def has_usage(self) -> bool:
        return self.input is not None or self.output is not None or self.total is not None

    @property
    def reported(self) -> int:
        if not self.complete and self.total is not None:
            return self.total
        return sum(self.pair)

    @property
    def complete(self) -> bool:
        return self.input is not None and (
            self.output is not None or self.operation == "embeddings"
        )


def _identifier(raw: Any, length: int) -> str:
    if (
        not isinstance(raw, str)
        or len(raw) != length
        or not re.fullmatch("[a-fA-F0-9]+", raw)
        or not int(raw, 16)
    ):
        raise ValueError(f"expected a nonzero {length}-digit hex id")
    return raw.lower()


def _number(value: Any) -> int:
    if isinstance(value, str) and re.fullmatch("[0-9]{1,20}", value):
        value = int(value)
    if type(value) is not int or value < 0 or value > 2**64 - 1:
        raise ValueError("expected a non-negative integer")
    return value


def _attributes(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, list):
        raise ValueError("invalid attributes")
    result = {}
    for item in raw:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("key"), str)
            or not isinstance(item.get("value"), dict)
        ):
            raise ValueError("invalid OTLP attribute")
        key, wrapped = item["key"], item["value"]
        if key in result:
            raise ValueError("repeated OTLP attribute key")
        result[key] = wrapped.get("intValue", wrapped.get("stringValue"))
    return result


def parse_span(raw: dict, *, names: bool = False) -> Span:
    attrs = _attributes(raw.get("attributes", {}))
    op = attrs.get("gen_ai.operation.name")
    if not isinstance(op, str) or op not in OPERATIONS:
        op = KIND_MAP.get(str(attrs.get("openinference.span.kind")), "step")
    parent = raw.get("parentSpanId")
    start = _number(raw.get("startTimeUnixNano", 0))
    end = _number(raw.get("endTimeUnixNano", start))
    if end < start:
        raise ValueError("end time precedes start")

    usage = {}
    conflict = False
    for field, keys in KEYS.items():
        values = [_number(attrs[k]) for k in keys if k in attrs]
        usage[field] = values[0] if values else None
        conflict |= len(set(values)) > 1
    aggregate = any(key in attrs for key in AGGREGATE)
    if aggregate:
        for field, key in zip(("input", "output"), AGGREGATE, strict=True):
            if key in attrs:
                value = _number(attrs[key])
                conflict |= usage[field] not in (None, value)
                usage[field] = value
    if op == "step" and "gen_ai.operation.name" not in attrs and "llm.token_count.prompt" in attrs:
        op = "chat"

    if usage["total"] is not None:
        known = (usage["input"] or 0) + (usage["output"] or 0)
        complete = usage["input"] is not None and (
            usage["output"] is not None or op == "embeddings"
        )
        conflict |= known > usage["total"] or (complete and known != usage["total"])

    response = attrs.get("gen_ai.response.id")
    provider = (
        attrs.get("gen_ai.provider.name") or attrs.get("gen_ai.system") or attrs.get("llm.provider")
    )
    response_key = attrs.get("spancensus.response_key")
    if response_key is not None and (
        not isinstance(response_key, str) or not re.fullmatch("[a-f0-9]{64}", response_key)
    ):
        raise ValueError("invalid response key")
    if (
        isinstance(provider, str)
        and provider.strip()
        and isinstance(response, str)
        and response.strip()
    ):
        pair = json.dumps([provider.lower(), response], separators=(",", ":"))
        response_key = hashlib.sha256(pair.encode("ascii")).hexdigest()
    name = raw.get("name") if names else None
    if not isinstance(name, str) or not name:
        name = op
    name = "".join(c if c.isprintable() else " " for c in name[:100])
    return Span(
        trace_id=_identifier(raw.get("traceId"), 32),
        span_id=_identifier(raw.get("spanId"), 16),
        parent_id=None if parent in (None, "", "0" * 16) else _identifier(parent, 16),
        operation=op,
        name=name,
        start=start,
        end=end,
        response_key=response_key,
        aggregate=aggregate,
        conflicting_alias=conflict,
        **usage,
    )


def _objects(items: Any) -> Iterator[dict]:
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise ValueError("expected a JSON array of objects")
    yield from items


def _records(document: Any) -> Iterator[dict]:
    for obj in _objects(document if isinstance(document, list) else [document]):
        if "resourceSpans" in obj:
            for resource in _objects(obj["resourceSpans"]):
                for scope in _objects(resource.get("scopeSpans")):
                    yield from _objects(scope.get("spans"))
        elif "spans" in obj:
            yield from _objects(obj["spans"])
        else:
            yield obj


def documents(stream: TextIO) -> list[dict]:
    """Decode an export once, before selecting the OTLP or session adapter."""
    data = stream.read().lstrip("\ufeff")
    try:
        documents = [json.loads(data)]
    except json.JSONDecodeError:
        documents = []
        for number, line in enumerate(data.splitlines(), 1):
            if not line.strip():
                continue
            try:
                documents.append(json.loads(line))
            except json.JSONDecodeError:
                raise ValueError(f"invalid JSON or JSONL near line {number}") from None
    return [obj for doc in documents for obj in _objects(doc if isinstance(doc, list) else [doc])]


def parse_export(objects: list[dict], *, names: bool = False) -> list[Span]:
    result = []
    for document in objects:
        for obj in _records(document):
            try:
                result.append(parse_span(obj, names=names))
            except ValueError as exc:
                raise ValueError(f"span {len(result) + 1}: {exc}") from None
    if not result:
        raise ValueError("no spans in input")
    return result


def load_spans(stream: TextIO, *, names: bool = False) -> list[Span]:
    """Accept a document or JSON Lines, including collector file-export batches."""
    return parse_export(documents(stream), names=names)
