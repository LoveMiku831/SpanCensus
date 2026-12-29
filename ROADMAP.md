# SpanCensus v0.9.0 roadmap

**Draft for review** · [简体中文摘要](#简体中文摘要) · [Validation](docs/validation.md) · [Research](docs/research.md) · [Architecture](docs/architecture.md) · [Changelog](CHANGELOG.md)

**When we shorten later copies of a tool result, do the same tasks still pass?**
Measure how much input the model actually receives, how much output it generates and how much input comes from cache across the entire task, including retries.

The proposed release target is an offline check that anyone can reproduce without credentials. A separate, optional pilot would measure real model usage. A regression or an inconclusive result is worth reporting. There is no release date or promised reduction.

## What v0.8.0 established

| Evidence | Checked baseline | Fixed-call estimate |
| --- | --- | --- |
| [Synthetic demo](docs/guide.md#test-a-shorter-result), default byte estimator | 8 calls, 17,000 input and 1,080 output tokens. About 3,023 input tokens come from repeated tool text. | Keep the first search result intact. Capping each later copy at 128 gives an estimated reduction of `7 × (267 − 128) = 973` input tokens. Of those, 139–973 could have been outside the original cache reads. |
| [Recorded requests](docs/validation.md#v080-release-checks), standalone `o200k_base` | 8 requests in 4 conversations, 2,641 reported input tokens. A direct scan and live capture through a mock transport agreed on 68 repeated text tokens. | Applying a cap of 16 separately in the two conversations with repeats gives `(26 − 16) + (42 − 16) = 36` projected tokens removed. |

Neither exercise sent shortened messages to a model. **973 and 36 are projections.** The cache bounds describe the original requests. A changed prefix can change subsequent cache hits, calls and answers.

[`plan_replay()`](spancensus/advice.py) selects the result with the most repeated tokens after a run. `ReplayBudget` can alert before a send. Both leave requests intact. [Paired comparison](examples/compare_runs.py) checks supplied outcomes and totals. It cannot grade a task or recover missing cache counters. Transcript retention remains [an inference](docs/accounting.md#inferred-retention).

### Recheck the synthetic baseline

From a checkout with Python 3.11+, run these offline checks.

```sh
python -B -S -m spancensus --demo --what-if 128
python -B -S -m spancensus --demo --what-if 128 --max-replay 3022
python -B -S -m unittest discover -s tests -p "test_replay.py"
```

The first command should project 16,027 input tokens and exit 0. The second should **exit 1** because the gate still checks 3,023 repeated tokens against a limit of 3,022. The tests should pass. Everything below is proposed work.

## P0 · Required for the offline evaluation

### M1 · Freeze the tasks and the shortening rule

Use four invented search tasks with a follow-up question. Check the final answer against a fixed answer key, independently of the model.

| Task | What it tests |
| --- | --- |
| The search result appears once | The policy must leave the request unchanged. |
| The answer is near the start | The shortened copy still contains the required fact. |
| The answer is beyond the cut | Losing a detail may cause a wrong answer or another search. |
| The same result returns after a gap | The next inclusion still counts as a later copy. |

- **A, baseline.** Keep every result intact.
- **B, candidate.** Select the first successful search result containing a single text block. Keep its first inclusion intact. On later inclusions of that same call ID and original text, keep the longest complete UTF-8 prefix within 512 bytes. This matches a cap of 128 units in the default byte estimator. Leave shorter results, changed originals and new calls alone.

Apply the policy to a fresh copy of the original history in the experiment harness. Select the target without looking at future calls. Record how many copies changed. Observe each final outbound request with [`LiveTracker`](spancensus/live.py). The first shortened copy counts as a new text version. A drop in `repeat_tokens` alone cannot show how much input changed.

**Acceptance.** Version the tasks, answer keys and offline request sequences together. Assert that A and B are identical on the one-use control. Verify the precise bytes changed on each eligible copy, including a multibyte character at the cut and a return after a gap. A deliberately wrong answer to the tail case must fail its grader.

### M2 · Reconcile each pair and test the decision

Pair one A row and one B row by an opaque local `case` key for each task and repetition. Use `compare()` on complete pairs. Include unchanged cases and score timeouts as failures. Report planned, completed, changed and incomplete pair counts, passes in each arm, pass-to-fail regressions and fail-to-pass recoveries. A recovery never cancels a regression.

- Count model attempts, retries and tool calls in each arm. Sum final provider usage once per attempt, including failed attempts with usage. Check the sums independently against [the audit](spancensus/audit.py).
- Report **B minus A** for inclusive input `I`, output `O`, `I + O`, cache reads `R`, cache writes `W` and input outside reads `I − R`. [Normalize input](docs/accounting.md) before comparing. Reads and writes are already included.
- Track read and write coverage separately. If either arm lacks a counter on any attempt, mark the affected pair metrics unknown. Give the denominator for each aggregate.

**Offline acceptance.** Reproduce this invented pair. Input falls by 100 tokens while total use rises by 50 and input outside cache reads rises by 300.

| Tokens | I | O | I + O | R | W | I − R |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 1,000 | 100 | 1,100 | 800 | 0 | 200 |
| B | 900 | 250 | 1,150 | 400 | 0 | 500 |
| B − A | −100 | +150 | +50 | −400 | 0 | +300 |

- Run the same fixture twice with one documented, network-free command. Require identical aggregate output, zero deltas for A against itself and unchanged totals after reordering pairs.
- Remove one read counter. Both `ΔR` and `Δ(I − R)` must become unknown for that pair. Add a retry with usage and verify its input and output count exactly once.
- Block the usage comparison on missing or duplicate partners, incomplete input or output, or unresolved audit discrepancies. Preserve failure counts. A planted regression must block a recommendation even if token use falls.
- Check that synthetic markers in prompts, tool text, IDs and paths never reach published summaries or diagnostics. Keep the default CLI dependency-free and existing gates unchanged.

## P1 · Optional pilot with actual model usage

### M3 · Run both policies on the same tasks

Proceed only after M1 and M2 pass and the owner approves the model, data and hard limits on calls and spend. Keep model traffic out of CI. Use invented tasks only.

1. Pin the task and harness revisions, model version, prompts, tools, sampling settings, seed where supported, retry policy and stop limits. Start each run with fresh conversation and tool state.
2. Run each task in A/B order once and B/A order once. That gives 8 planned pairs across 16 task runs. Let each run choose its own subsequent calls. Capture complete requests in memory and attach final usage to every attempt.
3. Match initial cache conditions and isolate cache state between arms where possible. Record the cache setup and results by order. If isolation cannot be verified, label cache differences descriptive and flag possible carryover.

**Acceptance.** Provide the pinned protocol, reproduction command, coverage, paired outcomes and aggregate deltas after privacy review. Compare measured input change with the baseline projection only when target, encoding and cap match. Report extra calls and retries alongside the difference. Keep offline fixtures and model results separate. Eight pairs can reveal a failure but cannot establish equivalent quality across workloads.

## When to stop

- **Stop collection** on a privacy leak, configuration drift or exhaustion of an approved limit. Release only reviewed aggregates from the pilot. Never upload raw sessions, prompts, tool results, private identifiers, local paths, credentials or full reports.
- **Withhold a recommendation** on any regression, incomplete pairing or unreliable usage. If no eligible copy changed, the pilot did not test shortening. Report any increase in output, attempts, total tokens or input outside cache reads. Unknown cache coverage prevents a conclusion about cache impact. Token counts alone cannot establish a bill.

## Scope and open decisions

Keep the experiment in the evaluation harness. Production request rewriting, pricing, new dashboards and a provider comparison are out of scope. Major refactors require prior owner approval.

Before the pilot, choose a model with suitable usage detail, a cache isolation method and a budget. Before expanding beyond the pilot, agree on the task mix, repetitions and acceptable quality and usage thresholds. Publish negative findings alongside positive ones.

[Community work](CONTRIBUTING.md#review-and-ownership) stays independent of these milestones. The guide example [#5](https://github.com/LoveMiku831/SpanCensus/issues/5), comparison error tests [#6](https://github.com/LoveMiku831/SpanCensus/issues/6), budget isolation [#7](https://github.com/LoveMiku831/SpanCensus/issues/7), clipboard fallback [#8](https://github.com/LoveMiku831/SpanCensus/issues/8), unavailable estimates [#9](https://github.com/LoveMiku831/SpanCensus/issues/9) and HTTPX example [#10](https://github.com/LoveMiku831/SpanCensus/issues/10) remain reserved for contributors.

## 简体中文摘要

v0.8.0 的 **973** 和 **36** 都是固定调用轨迹下的试算，未实测缩短后的任务质量、用量或费用。v0.9.0 优先用四类虚构任务离线验证配对和计量方法。实验组首次保留全文，只缩短同一结果的后续副本。

真实模型试验需另行批准并限定预算。建议先做 8 组配对试验，逐项核对成败、实际输入与输出、重试和缓存读写。缺失值按未知处理。出现任务退步或证据不完整时暂停推荐，隐私泄露或预算耗尽时停止采集。社区 #5–#10 保持独立。本草案不承诺收益或发布日期。
