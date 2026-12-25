# Token accounting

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
