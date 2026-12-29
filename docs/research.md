# Does shortening a repeated tool result help?

**Proposed evaluation for v0.9.0.** No paired live results are available yet. See the [roadmap](../ROADMAP.md) for scope and [recorded workloads](validation.md) for completed checks.

## What the current evidence supports

| Evidence | Observation | Interpretation |
|---|---|---|
| [Synthetic demo](../spancensus/demo.py), default byte estimate | 17,000 input tokens. One result appears eight times. | At a fixed call count, keeping 128 tokens per later copy projects 973 fewer input tokens. The original uncached portion of that cut is bounded by 139–973. |
| [Eight recorded requests](validation.md#v080-release-checks), four conversations | Two repeated texts measured separately with `o200k_base` total 68 tokens. | Keeping 16 tokens per later copy projects 36 fewer across the two affected conversations. This replay made no new model calls. |
| [Forty recorded traces](validation.md#recorded-calls) | 521 tool events, 18 revisit pairs and 11 explicit misses. | A revisit can be necessary. These counts alone do not establish avoidable work. |

The demo and the recording use different inputs, caps and counting methods. Keep their results separate. To reproduce the demo offline, run the following from the source tree.

```sh
python -m spancensus --demo --what-if 128
python -m spancensus --demo --what-if 128 --json
```

The JSON separates `what_if` from recorded `summary` and `failed_gates`. The [validation guide](validation.md#live-transport-replay) explains how to reproduce the recording check.

## Run a fair comparison

**Question.** For the same task and acceptance test, does a policy that shortens later copies reduce total input while preserving correct outcomes?

1. **Define success before running.** Select permitted tasks with deterministic checks. Include cases that need a detail near the end, cases with no repeat, and ones that can recover by calling the tool again. Freeze the task revision, environment, model snapshot, tool contracts, limits, retry policy, evaluator and trial count. Predeclare a budget, stopping rules and the smallest useful effect.
2. **Pair attempts.** Give each task and repetition a unique local pair key. Reset state for each arm. Keep full results in the baseline. In the candidate preserve the first inclusion and change only the agreed later copies. Specify the selection rule, length unit, cap, truncation behavior and handling of structured or unsupported content. Choose targets from information available at send time. Using the largest result selected after the run would give the candidate hindsight.
3. **Control order.** Balance which arm runs first. Match seeds where supported. Separate cold and warm cache conditions where possible. Mark unknown cache state explicitly and record any carryover. Retain retries, tool rereads, timeouts and failed tasks in the accounting.
4. **Measure the entire run.** Evaluate each arm independently against the frozen checks. Include all model calls, output tokens and extra input from recovery attempts. A shorter result may be counted as a new version or trigger another read. A decrease in `repeat_tokens` alone cannot answer the question.
5. **Review the pairs.** Report pass-to-fail regressions separately from recoveries. Check for missing pairs and incomplete usage before interpreting totals. Run another set of paired trials when nondeterminism could explain a change. State the sample size, spread and limitations.

## Measurement contract

| Keep locally | Use |
|---|---|
| Opaque pair key, arm and independent pass flag | Inspect each regression. Keep the same expected set of keys for both arms. |
| Complete provider input and output, model calls, tool executions and retries | Compute candidate minus baseline for each pair, then report totals and per-task variation. Negative token deltas mean a reduction. |
| Cache reads, writes and coverage, when available | Treat cache fields according to the provider's usage semantics. Never turn missing cache data into zero or add already included subsets twice. |
| Failure class, timeouts, elapsed time and missing-usage flags | Account for excluded or incomplete results separately. Preserve the planned denominator and explain exclusions. |
| Actual charges, if independently available | Report billing only for the covered runs with a known accounting basis. Do not convert the demo slider or original cache bounds into dollars. |

Use [the existing comparison command](guide.md#verify-the-outcome) for **complete** pairs. It accepts `case`, `passed`, `input` and `output` and reports aggregate counts. It cannot validate task success, recover missing observations, measure cache effects or establish statistical confidence. Keep the richer study records separate. A zero exit code alone is insufficient evidence of an improvement.

## Publication check

- Stop on an unintended data disclosure, a budget breach or a broken evaluator. Investigate every new failure. Keep a negative or inconclusive outcome visible.
- Publish only reviewed aggregate results, the method, versions and reproducible synthetic checks. Keep raw logs, credentials, identifiers, tool content, individual reports and campaign material private.
- Name the baseline, policy and workload in any result. Separate projected reductions, measured token changes and verified charges. Use the [changelog](../CHANGELOG.md) for shipped behavior.

## 中文摘要

这是一份实验方案。现有的 973 和 36 都是固定调用轨迹下的试算。后续应在相同任务、环境和验收条件下对照运行，分别核对任务退步、恢复、重试及全程输入输出。缺失缓存数据时保留未知状态。没有独立费用依据时，只报告用量变化。
