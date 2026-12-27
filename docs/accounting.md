# Token accounting

## Tool behavior

A repeated result in a later context counts toward replay. A new tool invocation with a distinct ID can trigger a behavior check. One invocation contributes at most once, including when later requests contain a transformed version. Live captures, complete requests and native Codex / Claude Code records can supply evidence. OTLP usage alone and v0.4 captures lack argument equality information.

Call `live.produced(id, content, name="Grep", arguments={"pattern": query}, is_error=False, parallel=False)` for each completion. Use the same tool ID when constructing messages. Set `is_error=True` for failed attempts and `parallel=True` for members of concurrent batches. Call `live.boundary()` to clear behavior history between tasks while still tracking context. Use a new tracker for each branch. A callback can react during execution.

```python
from spancensus import LiveTracker

def handle(event):
    observations = event.get("observations", []) if event["event"] == "request" else [event]
    for item in observations:
        if "loop" in item.get("alerts", []):
            print("Check the agent stop condition")

with LiveTracker(on_event=handle) as live:
    for n in range(3):
        live.produced(str(n), "No files found", name="Glob", arguments={"pattern": "*.missing"})
```

The callback sees a new loop once, when the third cycle completes. File replay coalesces further cycles and displays first and last tool spans. With only request snapshots, the first appearance of a new tool ID is the observation point. Supply matching call blocks for arguments. The detector treats multiple results first seen together as a possible parallel batch. Native adapters use invocation order, flag shared issuing model calls as batches and reset on observed boundaries. Hidden edits, omitted tools or unknown batch membership can affect classification.

| Rule for `--fail-on` | Required evidence |
|---|---|
| `repeated-read` | Same full name and arguments, including range and scope, and same text as the last matching operation. JSON key order does not matter. A possible change of state in between creates a separate, informational `revisit`. |
| `empty-search` | A recognized search with an explicit zero-result marker, such as `No files found`, `No matches found`, `[]` or a supported empty JSON result list. Blank output alone is insufficient. |
| `repeated-empty-search` | The previous search with identical arguments was also empty. This is a subset of empty searches. |
| `search-streak` | Three or more consecutive serial misses, even if queries change. One finding per streak. |
| `loop` | At least three consecutive cycles with the same ordered operations and text outcomes. Shortest period 1–6 tools. A changing result breaks that match. |

The detector recognizes a bounded [set of read, search and lookup tools](../spancensus/detect.py), including simple literal shell reads and searches. It never runs captured commands. Errors, writes, missing results, unknown tools and unsupported content break active runs. Parallel actions cannot form serial loops or miss streaks. Review coverage before interpreting zero findings. A selected gate exits 1 on a match, an open capture or no eligible calls for that rule. Partial coverage can still pass. `--strict` separately checks usage integrity.

Schema 2 adds only local equality ordinals for arguments and outcomes, fixed categories, flags and rule names. The keyed fingerprints stay in memory. No arguments, results, URLs, original names or IDs enter the live log. Metadata and temporal patterns can still be sensitive. A gate identifies evidence worth inspecting. It cannot establish agent intent, wasted money or whether an individual search was necessary.

## Live capture

`LiveTracker` represents a single ordered, client-managed conversation. Pass a fresh path for an exclusive-create JSONL file, `on_event=callback` for detached metadata dictionaries, or both. Each event is flushed before the synchronous callback runs. Use `with` to emit the end marker. A running or truncated capture is reviewable and fails strict checks. A partial final JSON line must finish writing before import. I/O, callback and validation exceptions propagate.

1. Call `produced(tool_id, content)` once at tool completion to measure the original, even if the harness never inserts it. This step is optional. A snapshot alone cannot prove when a tool ran.
2. Call `request(body)` immediately before each attempt, including retries. It returns a local ticket. Accepted requests carry complete Chat or Anthropic `messages` or a Responses `input` array. Never supply deltas, server-held history, branches or merged sessions. A reference via `previous_response_id` or `conversation` is rejected. A missing result means absent from this observed array only.
3. Call `finish(ticket, usage)` once with numeric provider usage, including final usage for streams. Out-of-order completions do not reorder the timeline. Missing usage keeps the text evidence visible and blocks strict gates. A recorded attempt does not prove delivery or billing.

For buffered JSON requests on a dedicated HTTPX client, install `.[httpx]` and use the hook in place of `request`.

```python
import httpx
from spancensus import LiveTracker

def run(url, headers, body):
    with LiveTracker("capture.jsonl") as live, httpx.Client(
        event_hooks={"request": [live.httpx_request]}
    ) as client:
        response = client.post(url, headers=headers, json=body)
        response.raise_for_status()
        live.finish(response.request.extensions["spancensus"], response.json()["usage"])
        return response
```

Use `async_httpx_request` for an async client. The hook matches POST paths ending in `/chat/completions`, `/responses` or `/messages`. It leaves responses and streams untouched. Register it after body transformations. Use the direct API for other endpoints.

**Privacy and accuracy.** The tracker reads text in memory. It matches local tool IDs and length-prefixed UTF-8 text blocks using a fresh in-memory key per instance. Neither fingerprints, raw IDs, names, bodies, arguments, URLs nor headers are serialized. Local ordinal and version numbers, relative microseconds, coverage, sizes, movement and usage still reveal patterns. Protect files and callbacks accordingly. This contract does not cover other SDK loggers or process dumps.

`first` counts a version's first inclusion, `repeat` an adjacent inclusion and `returned` an older version seen again. `revised` marks a version switch, including when the original was shortened before sending. `omitted` means no version of that result appeared in the next complete request. The final observation is not an eviction. Exact matching covers supported text blocks only. Other blocks are marked partial or unsupported. Live replay uses the encoding captured at collection time, even without tokenizer packages on the analysis machine. Estimates, cache bounds and provider usage remain separate.

## Repeated tool text

Tool replay is an attribution within model inputs. It never adds to or subtracts from the model ledger. The request number follows input order, starting at one within each session. A result's first inclusion contributes to `first_tokens`. Only subsequent calls contribute to `repeat_tokens`.

### Observed content

Supply one complete, chronological snapshot per request. Include a unique request ID and a session ID scoped to that conversation. Each input must contain the actual messages sent to the model. Sending only the latest delta, or relying on a server-side conversation ID, cannot establish what the model saw.

```json
{"type":"request","session_id":"one","request_id":"a","messages":[{"role":"tool","tool_call_id":"t","content":"found 2 matches"}],"usage":{"prompt_tokens":120,"completion_tokens":8}}
{"type":"request","session_id":"one","request_id":"b","messages":[{"role":"tool","tool_call_id":"t","content":"found 2 matches"}],"usage":{"prompt_tokens":140,"completion_tokens":6}}
```

Use Chat-style tool messages, Responses `input` arrays with `function_call_output`, or Anthropic user messages with `tool_result` blocks. For native Anthropic usage include the separate cache fields when available. An identical request redelivery is skipped. Conflicting records with the same request ID are rejected. Distinct requests with identical contents still count independently.

Within each session, a result is identified by the tool call ID and a local digest of the ordered, length-prefixed UTF-8 text blocks. A revised or shortened result creates a separate version. Equal text from another tool call does not imply reuse. A disappearance followed by a reappearance leaves a gap in the one-based inclusive `ranges`. The digest is never included in output.

### Inferred retention

For Codex and Claude Code, a tool result enters the next recorded model input. A result preceding its own pending Codex usage record is held until that issuing record has been processed. The simulation retains it across later calls until an observed compaction, abort, rollback, detected branch discontinuity, input shrink or replacement. An input shrink drops earlier results but allows fresh ones. History is isolated by session and recognized agent scope. Unreported trimming and server-side caching are invisible. These scenarios cannot prove payload inclusion.

### Units and coverage

The default `bytes` method rounds each text block's UTF-8 byte length divided by four upward. Optional `o200k_base` counts standalone text with tiktoken. It is a reference encoding and can differ from a provider tokenizer. Neither includes tool schemas, message framing, or image tokens. Calls with unknown input size or a larger candidate tool payload than the input are excluded from attribution. These exclusions and partial blocks are reported explicitly. The `--max-replay` gate requires observed request snapshots without those coverage issues. Session-only estimates cannot authorize a pass. Only like-for-like evidence modes and encodings receive a replay delta.

Live captures preserve observed text membership when usage has not arrived. Missing usage remains a review issue. If a known input is smaller than the measured text, the lifecycle still records presence and the token ledger excludes the inconsistent attribution.

For a request with input I, cache reads C and repeated tool text R, the portion outside cache reads is between `max(0, R - C)` and `min(R, I - C)`. Compute this once per request over all repeated text together. Missing cache information widens the range to zero through R. Cache writes remain outside reads. Summed bounds are conditional on the selected text sizes and retention model.

The detailed view's length slider computes `sum(max(0, size - cap) * repeat_calls)` for the active trace. It excludes first inclusions and holds the trajectory fixed. Actual savings require re-running the workload and checking correctness and billing.

### Single-result estimate

The overview and `--what-if N` target the result with the most repeated tokens across all traces. Ties follow trace order, then report order. The result belongs to one trace and one text version. Its first appearance is preserved, including when repeats form several disjoint ranges. The overview starts at half the original size rounded down, capped at 128. A supplied limit above the original size leaves every copy unchanged.

Let `D = max(0, size - N)`. The projected decrease is `D * repeat_calls`. In each affected request, bound the portion of D originally outside cache reads by `max(0, D - C)` and `min(D, I - C)`. Use `[0, D]` for an unknown C, then sum the per-request bounds. These bounds describe the original cache allocation. Shortening an input may invalidate a cached prefix, change a response or cause extra calls.

The optional JSON field `what_if` uses zero-based trace and result indices into the audit, with one-based call numbers. Changing the slider does not change the recorded JSON or gate results. The pre-send `ReplayBudget` sums text on `repeat` and `returned` transitions, including across tool-pattern boundaries. Its callback is provisional because call usage and post-hoc exclusions may arrive later.

## Native session adapters

The auto-detected Codex adapter selects `token_usage_record.usage` when available in a session, ignores mirrored events and tracks independent thread-counter movement after the first record. A nonzero starting balance can be inherited from another session. Earlier rollouts use `event_msg.token_count.info.last_token_usage`, skipping unchanged cumulative snapshots and inherited compaction snapshots. A missing last usage can be derived from consecutive complete counters. A mixed old/new session uses the native per-response series only.

The Claude Code adapter keys fragments by message ID within each session and agent scope. It adds input, cache creation and cache reads as [specified by Anthropic](https://platform.claude.com/docs/en/build-with-claude/prompt-caching). Conflicting figures for one message are rejected. The sum of distinct stream result summaries cross-checks per-message counts when present. Cumulative or overlapping result events may themselves produce a gap. A difference requires investigation and never changes the per-call ledger automatically.

Native raw totals use the selected per-call series after normalization. Mirrored events and stream fragments do not contribute extra tokens. Native nodes use file-local IDs in recorded order. Tool nodes attach to the calling model when identified. Durations are unavailable. The adapter never follows referenced files.

## One ledger per trace

For every normalized row, including each of its redeliveries, the following equation holds.

```text
raw = counted + overlap + pending
overlap = delivery + response + rollup
```

**Raw** sums reported input and output across records, including explicit aggregate fields. An incomplete pair uses its declared total when available, otherwise only the known part. **Counted** selects complete inference records. **Overlap** excludes copies, shared responses and matching wrapper aggregates. **Pending** preserves unresolved amounts. A missing amount can still require review even when pending is zero. Review flags and amounts are independent.

The call tree's **Own** column shows counted usage attributed to that node. **Subtree** adds its counted descendants. Sum Own across rows or Subtree across roots. Summing Subtree across every row would reintroduce double counting.

## Accepted data

The reader accepts UTF-8 OTLP JSON with `resourceSpans[].scopeSpans[].spans[]`, collector files with one object per line, a span array, a `spans` envelope or individual span objects. See the [OTLP example](../examples/baseline.json) and [JSONL example](../examples/agent.jsonl). Each span needs a nonzero hexadecimal `traceId` (32 characters) and `spanId` (16 characters). `parentSpanId`, nanosecond timestamps and `name` are optional. Attributes can use OTLP key/value lists or simple dictionaries. Counts accept non-negative integers and decimal integer strings.

| Meaning | OpenTelemetry GenAI | OpenInference |
|---|---|---|
| Operation | `gen_ai.operation.name` | `openinference.span.kind` |
| Input | `gen_ai.usage.input_tokens` | `llm.token_count.prompt` |
| Output | `gen_ai.usage.output_tokens` | `llm.token_count.completion` |
| Cache reads | `gen_ai.usage.cache_read.input_tokens` | `llm.token_count.prompt_details.cache_read` |
| Cache writes | `gen_ai.usage.cache_creation.input_tokens` | `llm.token_count.prompt_details.cache_write` |
| Reasoning | `gen_ai.usage.reasoning.output_tokens` | `llm.token_count.completion_details.reasoning` |

Pydantic-style `gen_ai.aggregated_usage.input_tokens` and `output_tokens` are treated as wrapper totals. Extra aliases are listed in [ingest.py](../spancensus/ingest.py). A total field cross-checks a complete pair. Counters in two dialects are read once. Conflicting aliases require review. Cache and reasoning are subsets. A missing subset is unknown. Summary subset values sum only available detail records.

## Decision order

1. **Delivery.** Collapse identical normalized records with the same trace and span IDs. Retain the copy count and amount. Reject conflicting records for the same identity, invalid IDs, cycles and malformed counters. Attach an orphan as a root and flag its missing parent.
2. **Response.** Match only within a trace using provider plus response ID. Choose the deepest complete inference record, breaking ties by the number of reported detail fields, then start time and span ID. A matching response with the same input and output is overlap. Disagreement among complete inference records for that identity moves them to pending. A `fetch_response` only matches an existing inference. A provider name or response ID alone is insufficient.
3. **Inference.** Count complete `chat`, `generate_content`, `text_completion`, `realtime_inference` and `embeddings` spans. Embeddings can omit output. OpenInference LLM and EMBEDDING spans map to chat and embeddings. Equal sibling amounts are never an identity key. Equal nested amounts without comparable response keys stay counted with a review flag.
4. **Rollup.** Work from children to parents. An `invoke_agent`, `invoke_workflow`, OpenInference AGENT or CHAIN, or explicit aggregate can be excluded when its input and output separately match at least one counted descendant's subtree sum. A wrapper with no counted calls or a different pair stays pending in full. There is no invented residual charge.
5. **Review.** Incomplete inference records, unknown operations reporting usage, unmatched retrievals, orphan spans and invalid breakdowns require inspection. Strict mode and all limit checks fail closed. A context span with no usage contributes zero.

## Comparing runs

Each file is reconciled independently. Subtract the baseline totals from the candidate totals. The changed groups use the normalized operation and, when enabled, the display name (first 100 printable characters). Renames can look like one removed and one new group. This is aggregate attribution across runs. It does not infer causal relationships or match requests across traces.

## Limits

- The CLI reads a bounded export into memory. Large archives should be partitioned on trace boundaries. It does not decode OTLP protobuf, run a collector or query a provider.
- The input must use inclusive input/output counters. Native provider payloads can have different cache or compaction semantics. Convert them in instrumentation before auditing.
- Missing spans cannot be recovered. Different instrumentation may use different response IDs for one call, or reuse a placeholder ID. Inspect identity quality before relying on the totals.
- The exporter uses a deterministic provider/response digest for joins. Identifiers remain linkable. Reports preserve trace and span IDs. Keep original data and reports private unless reviewed.
- There is no price model. Observed tokens cannot establish billed usage or dollar savings.

## Reference material

- [OTLP JSON encoding](https://opentelemetry.io/docs/specs/otlp/#json-protobuf-encoding)
- [OpenTelemetry GenAI aggregation guidance](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/README.md)
- [OpenInference token attributes](https://github.com/Arize-ai/openinference/blob/main/spec/attributes/semantic-conventions.md)
- [Python SDK SpanExporter](https://opentelemetry-python.readthedocs.io/en/latest/sdk/trace.export.html)
