"""Emit a synthetic trace through the real SDK without calling a model."""

from pathlib import Path

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor

from spancensus.otel import CensusExporter

path = Path("local") / "sdk.jsonl"
path.parent.mkdir(exist_ok=True)

provider = TracerProvider()
provider.add_span_processor(SimpleSpanProcessor(CensusExporter(path)))
tracer = provider.get_tracer("example")
usage = {"gen_ai.usage.input_tokens": 720, "gen_ai.usage.output_tokens": 80}
with tracer.start_as_current_span(
    "private agent", attributes={"gen_ai.operation.name": "invoke_agent", **usage}
):
    with tracer.start_as_current_span("private model call") as call:
        call.set_attributes(
            {
                **usage,
                "gen_ai.operation.name": "chat",
                "gen_ai.provider.name": "example",
                "gen_ai.response.id": "sensitive-response-identifier",
                "gen_ai.input.messages": "sensitive-prompt",
                "gen_ai.usage.cache_read.input_tokens": 300,
            }
        )
provider.shutdown()
print(f"Appended one trace to {path}")
