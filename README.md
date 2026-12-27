# SpanCensus

[![CI](https://github.com/LoveMiku831/SpanCensus/actions/workflows/ci.yml/badge.svg)](https://github.com/LoveMiku831/SpanCensus/actions/workflows/ci.yml)
[![License MIT](https://img.shields.io/badge/license-MIT-6551ce)](LICENSE)
[简体中文](README.zh-CN.md) · [Counting rules](docs/accounting.md) · [Contributing](CONTRIBUTING.md)

**Where did the tokens go?**

SpanCensus shows how much the model read and generated, then points to a call or tool result worth checking. It separates text sent again, tools run again and usage reported twice. Analyze Codex or Claude Code logs, complete requests, live captures and OTLP exports locally.

[Get v0.6.0](https://github.com/LoveMiku831/SpanCensus/releases/tag/v0.6.0) · [Release notes](docs/releases/v0.6.0.md#english) · [Recorded workload study](docs/validation.md)

![Overview of input usage and a repeated two-step cycle](docs/overview.png)

## Try a report without installing Python

Download a sample and open the HTML file in a browser. Each file works offline and uses synthetic data. The report starts in Chinese for Chinese browser locales and English otherwise. You can switch languages in the header.

| Question | Download | What to try |
|---|---|---|
| How much input was sent again? | [Repeated input](https://github.com/LoveMiku831/SpanCensus/releases/download/v0.6.0/replay-0.6.0.html) | Select **Call 4** and follow its three results to the requests that reused them. |
| Did the agent repeat the same steps? | [Tool loop](https://github.com/LoveMiku831/SpanCensus/releases/download/v0.6.0/demo-0.6.0.html) | Select **Find the loop** to see two steps repeated three times. The log cannot isolate the cost of the loop. |
| Why did usage rise? | [Baseline comparison](https://github.com/LoveMiku831/SpanCensus/releases/download/v0.6.0/baseline-0.6.0.html) | Select **Compare calls** to see where the extra 600 input tokens went. The total already excludes 14,700 duplicate tokens. |

## Start with a finding

New HTML reports open on **Overview**. See what the model read and generated, which figures are estimates, and where to start investigating. Without a comparable baseline, the breakdown alone cannot establish whether usage is unusually high. Select **How to read this** for a short explanation of the terms.

- Select the suggested check or a ranked row to open **Detailed report** at the relevant evidence. Each list shows up to five entries across all traces.
- In a call's details, select a repeated result to find the corresponding request in the matrix. Use **Overview** to return.
- Open **Detailed report** directly for the full tree, accounting decisions, behavior filters and length simulator. Both views share the same audit. Export JSON always includes the complete run.

## Install or upgrade to v0.6.0

Use Python 3.11 or newer. The default CLI has no third-party runtime dependencies. Replace `session.jsonl` with a local log or trace export.

```sh
python -m pip install --upgrade https://github.com/LoveMiku831/SpanCensus/releases/download/v0.6.0/spancensus-0.6.0-py3-none-any.whl
python -m spancensus session.jsonl --html report.html
```

Open `report.html` in a browser. Existing HTML files keep the interface they were generated with. Rerun `--html` on the original input to get the new views. The examples below use the [v0.6.0 source tree](https://github.com/LoveMiku831/SpanCensus/tree/v0.6.0).

```sh
git clone --branch v0.6.0 --depth 1 https://github.com/LoveMiku831/SpanCensus.git
cd SpanCensus
```

## Try a loop detector

From the project root, choose a fresh capture path.

```sh
python -m examples.live live.jsonl
python -m spancensus live.jsonl --html report.html
python -m spancensus live.jsonl --fail-on loop --fail-on repeated-empty-search
```

The last command intentionally exits 1. The synthetic agent alternates Read and Grep three times. Select **Find the loop** to highlight the sequence. Click the numbered tool spans to inspect the evidence. The **All** filter shows one loop, two repeated reads and three explicit misses. Single misses can be useful. Only selected rules affect the gate.

A [check on 40 recorded tasks](docs/validation.md#tool-behavior) matched 18 read pairs separated by other operations and 11 empty searches. Potential state changes keep those read pairs out of the repeated-read gate. The [rules and limits](docs/accounting.md#tool-behavior) explain coverage and parallel calls.

## Record a tool result without saving its text

The example above also tracks production, first inclusion, repeats, changes, omissions and returns. Supply the tool name and arguments at completion to enable behavior checks. They remain local to the matching process.

```python
from spancensus import LiveTracker

with LiveTracker("capture.jsonl") as live:
    live.produced("call-1", "full text", name="Read", arguments={"file_path": "notes.txt"})
    ticket = live.request({"messages": [
        {"role": "tool", "tool_call_id": "call-1", "content": "summary"}
    ]})
    live.finish(ticket, {"input_tokens": 50, "output_tokens": 6})
```

In a harness, pass the actual full outbound body and final usage. Use one tracker per conversation. Local ordinals, categories, timing, sizes, transitions, findings and usage still reveal patterns. Even `--names` cannot restore content. The [HTTPX hook and capture contract](docs/accounting.md#live-capture) cover retries, callbacks, unsupported inputs and delayed usage. [Eight recorded requests](docs/validation.md#live-transport-replay) passed a before-send check.

## Find repeated tool inputs

```sh
python -m spancensus examples/requests.jsonl --names --html report-replay.html
```

Open the file. The default estimate attributes 3,023 of 17,000 input tokens to repeated tool results. Choose **Call 4**. Its estimated 701 repeated tokens come from three results of 267, 220 and 214 tokens. Select `search_code` to locate its cell in the matrix.

Click a cell to inspect a request, then adjust the length cap. Green marks the first appearance of a result. Purple marks a later appearance with the same tool ID and text. The slider estimates how much repeated context a cap would remove if the sequence of calls stayed fixed.

| Available evidence | What the report can establish |
|---|---|
| Complete request snapshots | Match identical text across requests, including disappearance, changes and later returns. |
| Codex or Claude Code transcript | Estimate retention until compaction, a detected reset or a shrinking input. Actual requests may omit text sooner. |
| OTLP / OpenInference usage spans | Reconcile counts across layers. The metadata exporter deliberately omits tool bodies. |

The zero-dependency default estimates one token per four UTF-8 bytes, rounded up per text block. To check the same fixture with a different tokenizer and a CI limit, run the following. The optional tokenizer downloads its public vocabulary on first use.

```sh
python -m pip install ".[tokenizer]"
python -m spancensus examples/requests.jsonl --names --tokenizer o200k_base --max-replay 3631 --html report-replay.html
```

The **synthetic** fixture has 3,631 repeated tool-text tokens with this encoding. A single 324-token search result accounts for 2,268 across seven later requests. Repeated text already belongs to model input. Cache reads and changes in agent behavior affect the cost of trimming it.

In an [eight-request public recording](docs/validation.md#direct-request-evidence), two tool results recurred for a combined 68 text tokens. The same study shows how strongly a transcript-only estimate depends on assumed retention time.

### Analyze without writing prompt logs

Pass an iterable of dictionaries to Python. Each record contains `session_id`, `request_id`, the full `messages` or `input` array sent on that call and its response `usage`. The [JSONL format](docs/accounting.md#observed-content) also includes `"type":"request"` for CLI discovery.

```python
from spancensus import audit, load_requests

def measure(requests):
    run = load_requests(requests, encoding="bytes")
    return audit(run)["replay"]
```

This consumes the iterable in order, keeping numeric results and local identifiers in the output. Tool labels are opt-in. Only pass trusted labels when using `names=True`.

## Check for double counting

![SpanCensus showing the SDK response counted once at the gateway](docs/report.png)

With Python 3.11+ in the same checkout, compare two trace exports.

```sh
python -m spancensus examples/agent.jsonl --baseline examples/baseline.json --names --html report.html
```

Open `report.html` and choose **Compare calls** to see what changed. From **Overview**, select `sdk.chat` in the duplicate records list and follow **Counted in gateway.chat**.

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
| `--format auto` | Detect or explicitly require `otlp`, `codex`, `claude`, `requests` or `live`. |
| `--fail-on RULE` | Fail on a selected behavior such as `loop` or `repeated-empty-search`. Repeat the option to check multiple rules. |
| `--tokenizer NAME` | Select `bytes` or optional `o200k_base` for tool text. |
| `--max-replay N` | Limit repeated tool text in full requests or live captures. Fails on inferred history or incomplete text coverage. |
| `--html FILE` | Generate a standalone bilingual overview with links to the searchable call tree and evidence. |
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
