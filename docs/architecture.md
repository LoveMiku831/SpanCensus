# How a request becomes a report

[Start here](../README.md) · [Counting rules](accounting.md) · [Validation](validation.md) · [Research plan](research.md)

To follow one example, run `python -m spancensus --demo --what-if 128`. It uses synthetic requests and prints an estimate without writing a file. The same input can tell you three different things.

| Question | Evidence | Where to look |
|---|---|---|
| How much usage was recorded once? | Calls, response identity, wrapper totals and incomplete records | [Usage reconciliation](../spancensus/audit.py) |
| Which old tool results appeared in later requests? | Per-conversation tool IDs, text versions and membership in each request | [Replay](../spancensus/replay.py) |
| Did a tool actually run again? | Separate executions with comparable arguments and outcomes | [Behavior signals](../spancensus/detect.py) |

A single search can appear in eight requests without a second search. Its seven repeated copies already belong to the input count. Adding them to the usage total would count them twice.

## Follow the data

1. **Choose the evidence.** The [CLI](../spancensus/__main__.py) takes a file, stdin, synthetic data or an explicit `--latest` selection. [`load_run`](../spancensus/sessions.py) identifies the input format and produces a `Run`. [Ingestion](../spancensus/ingest.py) normalizes spans. The optional [OpenTelemetry exporter](../spancensus/otel.py) collects usage metadata.
2. **Build a history.** Full outbound snapshots let `load_requests` observe repeated result text. Codex and Claude Code transcripts support inferred retention. Span-only exports can reconcile usage without establishing text membership. Keep each evidence mode visible.
3. **Observe live calls.** Use one [`LiveTracker`](../spancensus/live.py) per conversation. Record tool completion with `produced`, pass the full outbound body to `request` before sending and give the returned ticket to `finish` with final usage. `ReplayBudget` can signal an overrun during the request event. The caller controls the send. Final usage may arrive later.
4. **Reconcile.** `audit` builds a call tree and accounts for reported usage as `raw = counted + overlap + pending`. Review flags can exist even when pending is zero. Replay and behavior are additional evidence. Their counters never increase the model total.
5. **Evaluate and display.** The CLI runs its gates on recorded usage before adding optional `what_if` output. [`plan_replay`](../spancensus/advice.py) keeps the first appearance, models one result and declines unsupported estimates. [Rendering](../spancensus/report.py) embeds the report and local assets in a self-contained page. The [overview](../spancensus/overview.js) adjusts one result. The [detailed view](../spancensus/report.html) can cap all results in a trace.

## Example to trace in a debugger

Use [the demo generator](../spancensus/demo.py) and [the advice tests](../tests/test_advice.py). In default byte mode, the demo records 17,000 input tokens. The estimated repeated portion across all results is 3,023. One 267-token result accounts for 1,869 of those tokens. With the same seven later requests, keeping 128 per copy projects a decrease of 973 and a new input total of 16,027. The original audit and gate decisions stay intact.

A harness that actually shortens a result creates a new text version. Inspect full-run usage and task outcomes to evaluate that change. See the [paired experiment](research.md).

## Where to make a change

| Change | First checks |
|---|---|
| Adapter, event order or identity | [Sessions](../tests/test_sessions.py), [live events](../tests/test_live.py), [replay](../tests/test_replay.py) |
| Overlap, incomplete records or new usage fields | [Audit](../tests/test_audit.py), [OpenTelemetry](../tests/test_otel.py) and [accounting examples](accounting.md) |
| Repeated actions, estimates or thresholds | [Detection](../tests/test_detect.py), [advice](../tests/test_advice.py), [CLI](../tests/test_cli.py) |
| Report, privacy, language or interaction | [Browser checks](../scripts/check_report.py) and [summary card](../spancensus/card.js) |
| Community review | [Read-only queue](../scripts/community.py) and [synthetic checks](../tests/test_community.py) |

## Privacy boundary

Keep raw sessions and request bodies local. A live event stream still exposes sizes, order and timing. Full reports can contain identifiers or names, particularly with `--names`. Treat them as private. The [public demo builder](../scripts/showcase.py) accepts only the bundled synthetic scenarios. Review any aggregates before sharing.

## 中文导读

先分清三个问题。核对总用量看调用记录，追踪同一份工具结果看请求里的文本版本，判断是否重新执行要看工具行为。重复输入已经计入原始输入。线上试算假设调用次数不变，缩短后是否真的省下 Token，需要重跑同一批任务并核对质量。
