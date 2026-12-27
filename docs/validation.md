# Validation on recorded workloads

The repository ships synthetic examples. The recordings used here stay outside the repository. The CLI inspects session directories only when you pass [`--latest codex` or `--latest claude`](guide.md#read-a-codex-or-claude-code-session). File, stdin and demo modes do not search for sessions. `scripts.validate` uses explicit input paths. `scripts.validate_live --public-tools` downloads the pinned public recordings into memory.

## v0.8.0 release checks

We replayed the [eight recorded requests](#direct-request-evidence) as four separate conversations. A zero-token repeat budget alerted on the first repeat in two conversations. The validator also counted repeats directly from the original call IDs and text. It checked the request number of every alert and the largest contributor in each conversation. All eight transport checks matched. None of the checked identifiers or tool outputs appeared in the serialized events, alerts or plans.

| Method | Observed repeated text, in tokens | Estimated reduction with 16 tokens per later copy |
|---|---:|---:|
| Standalone o200k_base | 68 | 36 |
| UTF-8 bytes divided by four | 83 | 51 |

The first row uses `(26 - 16) + (42 - 16)` across two conversations. No message was changed or sent to a model. This does not measure task completion or bill savings. The [paired comparison example](guide.md#verify-the-outcome) uses independent task outcomes for that follow-up.

The [40 recorded tool traces](#recorded-calls) again matched all 18 interrupted read pairs and 11 explicit misses. The scheduled and manually dispatched CI runs check these traces and the pinned eight-request recording on Python 3.12. The workflow checks the recording's SHA256 before loading it.

## v0.7.0 release checks

The public Claude Code stream linked below was placed in an isolated `CLAUDE_CONFIG_DIR/projects/<project>/` alongside an older invalid file and an ignored `agent-*` file. Running `--latest claude --json --html local/claude.html` produced the same audit as passing the stream explicitly. The JSON embedded in the HTML matched both. The 27 calls retained the known 10,937-token output gap and `--strict` exited 1 as expected.

The test checked 92 distinct string values of at least 18 characters from text, content and identifier fields for literal or JSON-escaped matches in the generated output. It found none, including no matches for the test project or filename markers. This is a sample check. Reports still contain timing, counts and activity patterns. Keep them private.

We also reran the [eight recorded requests](#live-transport-replay) and [40 tool traces](#recorded-calls). The direct and live counts agreed on 68 repeated text tokens, 18 interrupted read pairs and 11 empty searches. Only the aggregates are published.

## Native sessions

| Corpus | Independent check | Result |
|---|---|---|
| 63 local Codex rollouts | Sum individual response counters and compare to the thread counter movement, separately for input and output | 3,692 calls and 2,583 result events. All 63 sums matched. |
| [Recorded Claude Code stream](https://github.com/hoidn/agent-orchestration/blob/40ba78368d558aac904562437c87038bfbbe4a79/tests/experiments/fixtures/seed_set/claude-2.1.327-direct-stream.jsonl) | Group assistant fragments by message ID, then compare to the three separate result summaries | 54 fragments, 27 messages, 27 tool results. Input matched at 1,559,324. Output differed by **10,937** and strict mode failed as expected. |

The local sample used a fixed cutoff on both file modification and last event times. Of 95 files, 32 lacked native per-call records and were excluded. There were 32 compaction events, and 20 selected sessions began with nonzero prior usage. The independent check subtracts the initial offset (first cumulative value less the first response) from the final thread counter. Only the 51 multi-record sessions provide an independent increment after the first response. A match tests accounting consistency, not provider billing completeness.

The public Claude stream's per-message output sum was 267 and the three stream summaries summed to 11,204. SpanCensus reports this discrepancy without assigning missing output to an arbitrary call. These results describe one stream with multiple result events. Do not generalize its gap to other Claude Code logs.

### Reproduce locally

Use a directory of Codex rollouts and a local copy of the linked Claude Code JSONL. Each option also works independently. The sample sizes above describe one private corpus. It is not distributed with the project.

```sh
python -m scripts.validate --codex-dir /path/to/sessions --before 2026-12-25T08:00:00Z
python -m scripts.validate --claude /path/to/claude-stream.jsonl
python -m spancensus /path/to/claude-stream.jsonl --strict
```

The validation command exits successfully when the reader agrees with the independent calculation, including correctly exposing a gap. The last command is expected to exit 1 on this particular stream.

## How much tool text was actually repeated?

We used two independent kinds of evidence. Request snapshots reveal what was sent. Transcript order supports a retention scenario. Mixing those denominators produces misleading savings claims.

### Direct request evidence

We checked the pinned [Pydantic AI OpenAI Chat tool-search recording](https://github.com/pydantic/pydantic-ai/blob/8c7aa67952add9acc986805b649b9e5d6583c577/tests/cassettes/test_tool_search/test_tool_search_eval%5Bopenai-chat%5D.yaml). It has eight recorded requests across four conversations. The validator starts each conversation at its initial single-message request. It compares exact tool-call ID and text pairs in the original message arrays with SpanCensus results, then independently sums provider input counts. No requests were reissued.

| Measurement | Result |
|---|---:|
| Reported model input | 2,641 |
| Distinct text results | 4 |
| Tool text on first appearances, o200k_base | 84 |
| Text repeated in later requests, o200k_base | 26 + 42 = **68** |
| Repeated input as a share of reported input | 2.57% |
| Repeated text with the default byte heuristic | 83 |

The heuristic overshot by 22.1% relative to standalone tokenization on these two short repeats. Their presence is directly observable. Attribution counts exclude framing, images and token merges across field boundaries. Eight requests cannot establish a typical rate for agents.

### Transcript sensitivity

We counted text blocks in the 63 local rollouts with `o200k_base`. Ninety-nine of the 2,583 result events had non-text parts which were excluded. Eight sessions accounted for all estimated repeats. The table divides pooled repeat tokens by pooled input across all selected sessions. Each scenario stops at the same reset boundaries. The first use is excluded.

| Maximum additional inclusions per result | Estimated share of input |
|---|---:|
| 1 | 0.40% |
| 5 | 1.98% |
| 10 | 3.89% |
| Until the next reset | 38.19% |

Under the last scenario, request-level cache counters constrain the portion of estimated repeats outside cache reads to **0.11%–0.78% of all input**. Limiting each text result to 256 tokens would remove 78.70% of repeated tool text in that fixed trajectory. Neither statistic predicts a bill. Changing tool content can change prefix caching, model output quality and the number of subsequent calls. These figures are sensitive to long sessions and unknown context management.

### Reproduce the tool-text checks

Install the validation extra and save the linked upstream YAML locally. The optional tokenizer downloads its public vocabulary on first use. The command does not send text to a model. Use the first command from the repository root.

```sh
python -m pip install ".[validation]"
python -m scripts.validate --wire /path/to/recording.yaml --tokenizer o200k_base
python -m scripts.validate --wire /path/to/recording.yaml --tokenizer bytes
python -m scripts.validate --codex-dir /path/to/sessions --before 2026-12-25T08:00:00Z --tokenizer o200k_base --codex-html local-study.html
```

The optional HTML report orders sessions by estimated repeated text and replaces original identifiers. It contains usage metadata and should be kept private. The upstream recordings and the private study report are excluded from release artifacts.

## Live transport replay

Run `python -m scripts.validate_live --wire /path/to/recording.yaml --tokenizer o200k_base` with the validation extra and the [same pinned cassette](https://github.com/pydantic/pydantic-ai/blob/8c7aa67952add9acc986805b649b9e5d6583c577/tests/cassettes/test_tool_search/test_tool_search_eval%5Bopenai-chat%5D.yaml). An HTTPX mock transport receives the original parsed bodies serialized again. It checks body equality and that each request event already exists. Usage arrives in reverse order within each conversation. No model traffic is generated.

| Measure | Direct scan | Live capture |
|---|---:|---:|
| Conversations / requests | 4 / 8 | 4 / 8 |
| Provider input | 2,641 | 2,641 |
| Versions / repeated appearances | 4 / 2 | 4 / 2 |
| First / repeated text, o200k_base | 84 / 68 | 84 / 68 |
| First / repeated text, bytes estimate | 92 / 83 | 92 / 83 |

All eight transport checks passed. No mismatch in per-request order, versions, text sizes or input counts. No recorded tool ID or result string of at least eight characters matched the serialized events. Unit tests separately plant canaries in IDs, headers, messages, tool outputs and usage, then check JSONL, reports and callbacks. These checks cover this fixture and the tested fields. The cassette cannot establish original tool completion times, unseen outputs or live network delivery.

## Tool behavior

### Recorded calls

Run `python -m scripts.validate_live --public-tools` from a checkout. This opt-in check downloads pinned public recordings directly into memory. It skips no numbered task in the [AST tool experiment](https://github.com/taqu/ast-tool/tree/089bfb4f7b90fcda59f0ea8a1afeb554cf678b33/experimental/traces_noskill) from level 1 through 5, cases 001 through 008. It reads recorded tool invocations and never executes their commands.

| Observation | Direct comparison | SpanCensus |
|---|---:|---:|
| Tool events in 40 traces | 521 | 521 |
| Same Read arguments and identical return text as the prior read of that target | 18 pairs | 18 revisits, 0 uninterrupted repeats |
| Grep or Glob with an explicit empty marker | 11 | 11 |
| [Separate Claude Code recording](https://github.com/MadAppGang/claude-code/blob/6097ad4643f23b7645a9c99c329887b623b32e57/autotest/subagents/results/run-20260209-174657/explore-01/run1-transcript.jsonl) | 4 Grep calls, 2 explicit misses | 4 searches, 2 misses |

The direct scan compares full structured arguments and strings in memory. The live path uses only equality ordinals on re-import. All individual read-pair and miss positions matched in the 40 traces. The 18 matches crossed other operations that could change state, including delegation. They are visible for review and do not trip the repeated-read gate.

The 521 calls comprised 314 recognized reads, 62 searches, 143 unclassified operations and two errors. Recorded intervals overlap for 319 calls, leaving 119 eligible serial operations. No stable loop was flagged here. These data do not establish loop recall, general precision, or that any miss was avoidable. The recordings support tool behavior checks only. No provider usage or request lifecycle was invented.

A separate local regression used the earlier cutoff on the then-available files. 62 qualifying Codex sessions contained 3,182 model records with zero ledger mismatches. Only two of 2,059 unique tool invocations were eligible. Most were opaque wrappers or arbitrary code. No conclusion about wasted calls can be drawn from that coverage. This changing local sample is separate from the earlier 63-session study.

### Controlled positive and negative checks

Run `python -m scripts.validate_live --local-tools`. This offline check performs four real reads of the repository license alternating with four searches for an absent literal. It then starts a new task with three successful queries. The expected behavior is three repeated reads, four misses including three repeated misses, and one period-two loop. The callback first reported that loop on call six. The final report contained four cycles and no second loop. This is a deliberately constructed sequence of real file operations. No inference calls were made.

The CI suite runs the local control and checks the installed wheel's failure mode against the synthetic demonstration. Public downloads are opt-in. Neither the original recordings nor local reports are release assets.
