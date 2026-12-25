# SpanCensus

[![CI](https://github.com/LoveMiku831/SpanCensus/actions/workflows/ci.yml/badge.svg)](https://github.com/LoveMiku831/SpanCensus/actions/workflows/ci.yml)
[![License MIT](https://img.shields.io/badge/license-MIT-6551ce)](LICENSE)
[简体中文](README.zh-CN.md) · [Counting rules](docs/accounting.md) · [Contributing](CONTRIBUTING.md)

**Did the agent use more tokens, or did the tracing stack count them twice?**

SpanCensus reconciles LLM token usage across agent, SDK and gateway spans. Run it on an OTLP JSON export, or attach the optional Python exporter to your existing OpenTelemetry setup. The CLI runs offline with the Python standard library.

![SpanCensus showing the SDK response counted once at the gateway](docs/report.png)

## Try the two-run example

With Python 3.11+ and Git, run the following from a terminal.

```sh
git clone https://github.com/LoveMiku831/SpanCensus.git
cd SpanCensus
python -m spancensus examples/agent.jsonl --baseline examples/baseline.json --names --html report.html
```

Open `report.html` in your browser. Follow **Counted in gateway.chat** from the SDK span and expand **Largest change**.

| Synthetic PR review | Baseline | Current | Change |
|---|---:|---:|---:|
| Sum of reported records | 6,000 | 21,300 | +15,300 |
| Parent rollups | 0 | 9,600 | +9,600 |
| Same response at two layers | 0 | 3,000 | +3,000 |
| Duplicate delivery | 0 | 2,100 | +2,100 |
| **Counted model tokens** | **6,000** | **6,600** | **+600** |

All 600 additional tokens came from the input of `gateway.chat`. The three calls produced the same total output in both runs. The other 14,700 tokens are overlapping telemetry in this fixture. Removing those records does not lower a provider bill.

## Read a Codex or Claude Code session

Point the CLI at one local rollout or transcript. No agent configuration or live model access is required.

```sh
python -m spancensus examples/codex.jsonl --names --html codex.html
python -m spancensus examples/claude.jsonl --strict --json
```

Replace the example with a file under `~/.codex/sessions` or `~/.claude/projects`. Use `--format codex`, `--format claude` or `--format otlp` to require a specific input type. Native IDs are replaced with file-local numbers. Only enable `--names` on trusted tool and model labels. [Results on recorded workloads](docs/validation.md)

## Use your own traces

```sh
python -m pip install .
spancensus traces.json --html report.html
spancensus traces.jsonl --json > audit.json
spancensus candidate.json --baseline previous.json --max-growth 500 --max-overlap 0
```

Read a single OTLP/JSON trace export, collector JSON Lines batches, an array of span objects, or standard input with `-`. See the [supported attributes and limitations](docs/accounting.md). A run is the entire file. Compare equivalent workloads.

| Option | Behavior |
|---|---|
| `--baseline FILE` | Compare counted usage and overlap separately. Show changed groups by operation and optional name. |
| `--html FILE` | Write a standalone, searchable English/Chinese call tree with a timeline and a reason for each decision. |
| `--json` | Emit the full machine-readable report on stdout. Gate diagnostics go to stderr. |
| `--names` | Include original span names in both inputs. Enable only for trusted labels. |
| `--strict` | Fail if either file needs review or contains no counted calls. |
| `--max-tokens N` | Cap the candidate's counted total. |
| `--max-overlap N` | Cap duplicate tokens, independently of model usage. |
| `--max-growth N` | Cap the absolute increase in counted tokens over a baseline. |

All limits include the boundary and imply strict checks. Exit codes are **0** for a successful report, **1** for a failed check and **2** for invalid input, options or I/O. Without a check, an unresolved trace produces a report for inspection.

## Attach the OpenTelemetry plugin

Install the optional extra from the checkout. The short demo generates spans with the real Python SDK, without a model request.

```sh
python -m pip install ".[otel]"
python -m examples.record
spancensus local/sdk.jsonl --html report-sdk.html
```

In a running application, attach the exporter to the same SDK provider that receives your existing inference spans.

```python
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from spancensus.otel import CensusExporter

provider.add_span_processor(BatchSpanProcessor(CensusExporter("run.jsonl")))
# Run the instrumented workload, then flush before reading the file.
provider.force_flush()
```

The exporter appends a record per finished span. Use a fresh path per process and workload. Instrumentation must already supply token usage. The exporter records IDs, parent links, timing, recognized operation types, token counters and a digest for matching provider response IDs. It drops messages, tool arguments, events and raw provider IDs. Span names require `names=True` on export and `--names` on analysis. Trace IDs and timing can still identify a workload. Treat exports and reports as sensitive.

## When to use it

Use SpanCensus when rolling out a second instrumentation layer, investigating an unexpected usage jump, or enforcing an agent harness budget in CI. Keep your existing trace backend. This tool reads exports without modifying your spans.

The [OpenTelemetry GenAI guidance](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/README.md) describes overlap between layers. Examples reported in [Sentry](https://github.com/getsentry/sentry/issues/114914) and [MLflow](https://github.com/mlflow/mlflow/issues/22746) show why a flat sum can mislead. SpanCensus shows which rule accounted for each difference and sets aside ambiguous records for review.

Sampling, missing response identities and provider-specific billing rules limit what a trace can establish. See the [accounting contract](docs/accounting.md) before using it for decisions.

[MIT license](LICENSE) · [Report a reproducible issue](https://github.com/LoveMiku831/SpanCensus/issues)
