# Changelog

[Roadmap](ROADMAP.md) · [Release downloads](https://github.com/LoveMiku831/SpanCensus/releases) · [Validation](docs/validation.md)

This log groups changes by release tag. The roadmap is a proposal. Only tagged entries describe releases.

## Unreleased

- Added bilingual issue forms, a PR checklist, contribution guides, seven-day task reservations and a read-only community queue in [#4](https://github.com/LoveMiku831/SpanCensus/pull/4).
- Documented project ownership, architecture and a proposed protocol for paired task evaluations. No change to package behavior.

## [v0.8.0](docs/releases/v0.8.0.md)

- Estimate the input effect of shortening later copies of a tool result with `--what-if`, including bounds on original cache coverage.
- Receive a pre-send `ReplayBudget` alert. Compare paired task outcomes with [the evaluation example](examples/compare_runs.py).
- Try three [interactive examples](https://lovemiku831.github.io/SpanCensus/?lang=en) and run scheduled checks on pinned recordings.

## [v0.7.0](docs/releases/v0.7.0.md)

- Try an offline report with `--demo`, explicitly select recent local sessions with `--latest`, and preview summary text or a PNG before sharing.

## [v0.6.0](docs/releases/v0.6.0.md)

- Added an English and Chinese overview with links from findings to the underlying calls and tool results.

## [v0.5.0](https://github.com/LoveMiku831/SpanCensus/tree/v0.5.0)

- Added patterns for repeated reads, empty searches and recurring tool sequences.

## [v0.4.0](https://github.com/LoveMiku831/SpanCensus/tree/v0.4.0)

- Added live tracking for tool-result lifetimes and pre-send observation without writing message bodies to the event stream.

## [v0.3.0](https://github.com/LoveMiku831/SpanCensus/tree/v0.3.0)

- Added repeated tool text attribution, request snapshots, cache bounds and replay limits.

## [v0.2.0](https://github.com/LoveMiku831/SpanCensus/tree/v0.2.0)

- Added Codex and Claude Code session accounting and consistency checks.

## [v0.1.0](https://github.com/LoveMiku831/SpanCensus/tree/v0.1.0)

- Introduced trace-level reconciliation of model usage across nested spans.

## 中文速览

v0.8.0 提供单份工具结果的缩短试算、发送前预算提醒和任务对比示例。社区协作与研究文档归入未发布变更。规划中的实验尚无实测结论。
