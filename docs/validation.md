# Validation on recorded workloads

The repository contains invented examples only. These cross-checks ran locally with read-only inputs. The CLI never searches a home directory. The validation command reads only explicitly supplied paths.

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
