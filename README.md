# SpanCensus

[简体中文](README.zh-CN.md) · [User guide](docs/guide.md) · [Download v0.7.0](https://github.com/LoveMiku831/SpanCensus/releases/tag/v0.7.0) · [Release notes](docs/releases/v0.7.0.md#english)

**Why did my agent use so many tokens?** SpanCensus reads a local Codex or Claude Code session, request log or trace export. It shows what the model read, which tools ran again and where two records counted the same usage. Follow a finding to the exact call in a bilingual offline report.

![In eight synthetic calls, about 3,023 of 17,000 input tokens came from repeated tool results.](docs/summary.png)

## Investigate an example

A code search ran once. The agent then sent the same result to the model **seven more times**. At about 267 tokens per copy, that one result accounted for **1,869 repeated input tokens**. Could the later calls use a summary?

Expand a question here, even on a phone. All three examples use synthetic data.

<details>
<summary><b>Where did the 701 repeated tokens in call 4 come from?</b></summary>

The fourth call carried the search result (267 tokens), a source file (220) and test output (214). Together they made up about 701 of its 2,750 input tokens. Those 701 are already in the total. Caching and later calls affect any savings.

![Call 4 and its three sources of repeated input](docs/call-4.png)

In the [offline example](https://github.com/LoveMiku831/SpanCensus/releases/download/v0.7.0/replay-0.7.0.html), select **Call 4**, then **search_code**. The highlighted cell shows where that copy entered the request.

</details>

<details>
<summary><b>Did the agent actually run the tool again?</b></summary>

In a different run, the agent read a file and searched it three times with identical arguments and results. Check whether the agent should stop after an empty search. The log establishes the loop but cannot isolate its token cost.

[See the finding](docs/overview.png) · [Download the loop report](https://github.com/LoveMiku831/SpanCensus/releases/download/v0.7.0/demo-0.7.0.html)

</details>

<details>
<summary><b>Why did 21,300 reported tokens become 6,600?</b></summary>

The log counted some calls in several places. Subtracting 14,700 duplicate tokens leaves 6,600. Compared with the 6,000-token baseline, all 600 extra tokens came from input to `gateway.chat`. Correcting the log alone does not reduce a bill.

[See the call tree](docs/report.png) · [Download the comparison](https://github.com/LoveMiku831/SpanCensus/releases/download/v0.7.0/baseline-0.7.0.html)

</details>

## Try it locally

Use Python 3.11 or newer. No model key, server or third-party runtime dependencies are required.

```sh
python -m pip install --upgrade https://github.com/LoveMiku831/SpanCensus/releases/download/v0.7.0/spancensus-0.7.0-py3-none-any.whl
python -m spancensus --demo
```

Open `spancensus-demo.html` in your browser. **Overview** explains the numbers. **Detailed report** opens the call tree, filters and evidence. Switch languages at the top.

## Inspect your own session

Only `--latest` searches session directories. It reads one recent session across projects, which may still be active. Pass a path to select a specific run.

From this checkout, create the ignored `local/` directory once, then choose **one** command. Elsewhere, use a private directory outside your repository.

```sh
mkdir local
spancensus --latest codex --html local/codex.html
spancensus --latest claude --html local/claude.html
spancensus path/to/session.jsonl --html local/report.html
```

Transcripts can only suggest how long text stayed in context. Complete requests show which results were sent. The report labels estimates. For a fair comparison, use `--baseline` with a similar task.

**Sharing a finding?** Preview **Summary card** and copy its text or save a PNG. The card omits names, messages and IDs. Check whether the numbers themselves are sensitive. Keep full HTML reports, JSON and logs private.

## Go deeper

[Use CI budgets and capture tools](docs/guide.md) · [Counting rules](docs/accounting.md) · [Recorded workload validation](docs/validation.md) · [Contribute](CONTRIBUTING.md) · [MIT](LICENSE)
