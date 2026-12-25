import concurrent.futures
import tempfile
import unittest
from pathlib import Path

from spancensus import audit, load_spans

try:
    from opentelemetry.sdk.trace import TracerProvider
except ModuleNotFoundError:
    TracerProvider = None
else:
    from opentelemetry.sdk.trace.export import (
        BatchSpanProcessor,
        SimpleSpanProcessor,
        SpanExportResult,
    )

    from spancensus.otel import CensusExporter


@unittest.skipIf(TracerProvider is None, "install the otel extra to test the real SDK")
class ExporterTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.jsonl"
        self.provider = TracerProvider()
        self.addCleanup(self.provider.shutdown)
        self.tracer = self.provider.get_tracer("private-instrumentation")
        self.exporter = CensusExporter(self.path)

    def sample(self, i=0):
        usage = {"gen_ai.usage.input_tokens": 100, "gen_ai.usage.output_tokens": 10}
        with self.tracer.start_as_current_span(
            "private-agent", attributes={"gen_ai.operation.name": "invoke_agent", **usage}
        ):
            attrs = {
                "gen_ai.provider.name": "private-provider",
                "gen_ai.response.id": f"private-id-{i}",
                "gen_ai.operation.name": "chat",
                "gen_ai.input.messages": "private-prompt",
                "gen_ai.output.messages": "private-answer",
                **usage,
            }
            with self.tracer.start_as_current_span("private-sdk", attributes=attrs):
                with self.tracer.start_as_current_span(
                    "private-gateway", attributes=attrs
                ) as child:
                    child.add_event("private-event")

    def test_sdk_batch_export(self):
        self.provider.add_span_processor(BatchSpanProcessor(self.exporter))
        self.sample()
        self.assertTrue(self.provider.force_flush())
        self.assertTrue(self.exporter.force_flush())
        self.assertNotIn("private-", self.path.read_text(encoding="utf-8"))
        with self.path.open() as stream:
            totals = audit(load_spans(stream))["summary"]
        self.assertEqual((totals["raw"], totals["counted"], totals["review"]), (330, 110, 0))

    def test_concurrent_writes(self):
        self.provider.add_span_processor(SimpleSpanProcessor(self.exporter))
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(self.sample, range(30)))
        with self.path.open() as stream:
            result = audit(load_spans(stream))
        self.assertEqual(len(result["traces"]), 30)
        self.assertEqual(result["summary"]["counted"], 3300)

    def test_name_collection_opt_in(self):
        self.provider.add_span_processor(SimpleSpanProcessor(CensusExporter(self.path, names=True)))
        self.sample()
        text = self.path.read_text(encoding="utf-8")
        self.assertIn("private-agent", text)
        self.assertNotIn("private-prompt", text)

    def test_shutdown_and_failed_destination(self):
        self.exporter.shutdown()
        self.assertEqual(self.exporter.export([]), SpanExportResult.FAILURE)
        with self.assertLogs("spancensus.otel", level="ERROR"):
            self.assertEqual(CensusExporter(self.path.parent).export([]), SpanExportResult.FAILURE)
