# SpanCensus

**Why did one code search show up in eight model calls?** The agent searched once, then sent the result seven more times. SpanCensus shows which earlier tool results took up input, which tools actually ran again, and where the same usage was logged twice.

**[Try the interactive demo](https://lovemiku831.github.io/SpanCensus/?lang=en)** · [简体中文](README.zh-CN.md) · [Install](#try-it-locally) · [Developer guide](docs/guide.md) · [v0.8.0](https://github.com/LoveMiku831/SpanCensus/releases/tag/v0.8.0)

[![In eight synthetic calls, about 3,023 of 17,000 input tokens came from reused tool results. Open the interactive report.](docs/summary.png)](https://lovemiku831.github.io/SpanCensus/?lang=en)

## Try one change

In the synthetic [search example](https://lovemiku831.github.io/SpanCensus/?lang=en), the search result alone accounts for **1,869** of the **3,023** repeated input tokens. Keep it in full the first time. Move the slider to **128** for each later copy.

At the same call count, that removes about **973 input tokens**. Open the calculation to see how cache hits affect the estimate. To find the original evidence, select **Trace this result**.

| What do you want to check? | Try a report | Download for offline use |
|---|---|---|
| Which results went into call 4? | [Trace the 701 repeated tokens](https://lovemiku831.github.io/SpanCensus/?lang=en) | [Repeated input](https://github.com/LoveMiku831/SpanCensus/releases/download/v0.8.0/replay-0.8.0.html) |
| Is the agent stuck? | [Find a two-step loop](https://lovemiku831.github.io/SpanCensus/loop.html?lang=en) | [Tool loop](https://github.com/LoveMiku831/SpanCensus/releases/download/v0.8.0/demo-0.8.0.html) |
| Why did 21,300 tokens become 6,600? | [See which records overlap](https://lovemiku831.github.io/SpanCensus/baseline.html?lang=en) | [Comparison](https://github.com/LoveMiku831/SpanCensus/releases/download/v0.8.0/baseline-0.8.0.html) |

These examples use invented data. The demo needs no login, API key or log upload.

## Try it locally

Python 3.11+ is enough. The default CLI uses the standard library.

```sh
python -m pip install --upgrade https://github.com/LoveMiku831/SpanCensus/releases/download/v0.8.0/spancensus-0.8.0-py3-none-any.whl
python -m spancensus --demo
```

Open `spancensus-demo.html`. For a quick estimate without writing a file, run `python -m spancensus --demo --what-if 128`.

## Inspect your own session

Run one command from a private directory outside your repository. Use a path for a specific task. Only `--latest` searches across projects. It may select an active session.

```sh
python -m spancensus path/to/session.jsonl --html report.html
python -m spancensus --latest codex --html report-codex.html
python -m spancensus --latest claude --html report-claude.html
```

Codex and Claude Code logs support **estimates** of context retention. Complete requests and live captures show which text actually reappeared. OTLP exports help reconcile duplicate records.

**Sharing a finding?** Use the summary card for a text or PNG preview without names, messages or IDs. Check whether the numbers are sensitive. Keep full reports, exports and logs private.

## Contribute

[Pick a first issue](https://github.com/LoveMiku831/SpanCensus/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22%20no%3Aassignee%20-label%3Aclaimed%20-label%3Amaintainer) · [Browse available tasks](https://github.com/LoveMiku831/SpanCensus/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22help%20wanted%22%20no%3Aassignee%20-label%3Aclaimed%20-label%3Amaintainer) · [Report a bug or ask a question](https://github.com/LoveMiku831/SpanCensus/issues/new/choose)

Check the comments, then write `I'd like to take this` to reserve a task for seven days. [How to contribute](CONTRIBUTING.md) covers setup, review and safe examples. Use invented data only.

## For developers

[Set live alerts and compare task outcomes](docs/guide.md#test-a-shorter-result) · [Counting rules](docs/accounting.md) · [Recorded workloads](docs/validation.md) · [Contribute](CONTRIBUTING.md) · [MIT](LICENSE)

Follow the [v0.9.0 proposal](ROADMAP.md) and its [experiment design](docs/research.md), or check [what shipped](CHANGELOG.md). The [architecture guide](docs/architecture.md) maps each finding to its code and tests. See [working agreements](AGENTS.md) for handoffs.
