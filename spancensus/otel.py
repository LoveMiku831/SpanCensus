"""Optional metadata-only exporter for an existing Python OpenTelemetry provider."""

import json
import logging
from collections.abc import Sequence
from pathlib import Path
from threading import Lock

from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

from .ingest import AGGREGATE, KEYS, parse_span

logger = logging.getLogger(__name__)
_USAGE = {key for keys in KEYS.values() for key in keys} | set(AGGREGATE)


def _record(source: ReadableSpan, names: bool) -> dict:
    context = source.get_span_context()
    raw = {
        "traceId": f"{context.trace_id:032x}",
        "spanId": f"{context.span_id:016x}",
        "parentSpanId": f"{source.parent.span_id:016x}" if source.parent else "",
        "startTimeUnixNano": str(source.start_time),
        "endTimeUnixNano": str(source.end_time),
    }
    attrs = dict(source.attributes or {})
    span = parse_span({**raw, "attributes": attrs, "name": source.name}, names=names)
    # Only validated integers, a fixed vocabulary and an opaque join key leave this function.
    safe = {key: int(attrs[key]) for key in _USAGE if key in attrs}
    safe["gen_ai.operation.name"] = span.operation
    if span.response_key:
        safe["spancensus.response_key"] = span.response_key
    if names:
        raw["name"] = span.name
    return {**raw, "attributes": safe}


class CensusExporter(SpanExporter):
    """Append one JSON line per span. Use one destination per process."""

    def __init__(self, path: str | Path, *, names: bool = False):
        self.path = Path(path)
        self.names = names
        self._lock = Lock()
        self._closed = False

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        try:
            batch = "".join(
                json.dumps(_record(s, self.names), sort_keys=True) + "\n" for s in spans
            )
            with self._lock:
                if self._closed:
                    return SpanExportResult.FAILURE
                with self.path.open("a", encoding="utf-8") as stream:
                    stream.write(batch)
            return SpanExportResult.SUCCESS
        except (OSError, ValueError, TypeError):
            logger.error("SpanCensus export failed. Check destination and token field types.")
            return SpanExportResult.FAILURE

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        # Each export closes its file before releasing the lock.
        if not self._lock.acquire(timeout=max(0, timeout_millis) / 1000):
            return False
        self._lock.release()
        return True

    def shutdown(self) -> None:
        with self._lock:
            self._closed = True
