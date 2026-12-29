# Contributing

[简体中文](CONTRIBUTING.zh-CN.md) · [First tasks](https://github.com/LoveMiku831/SpanCensus/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22%20no%3Aassignee%20-label%3Aclaimed%20-label%3Amaintainer) · [All available tasks](https://github.com/LoveMiku831/SpanCensus/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22help%20wanted%22%20no%3Aassignee%20-label%3Aclaimed%20-label%3Amaintainer) · [Report a problem](https://github.com/LoveMiku831/SpanCensus/issues/new/choose)

English and Chinese are both welcome. Try `python -m spancensus --demo --what-if 128` from a checkout with Python 3.11+. You can reproduce a bug, clarify a guide or check a calculation without a model key.

## Claim one task

1. Find a `help wanted` issue. Check its assignee, comments and linked pull requests first. `good first issue` is a starting point. `agent-ready` identifies a scoped task with files and checks.
2. Leave a new comment containing only `I'd like to take this` or `我来认领`. The first eligible comment reserves it for **seven days**, starting at the comment time. Allow time for the assignee and `claimed` label to appear. When in doubt, wait for confirmation before starting a competing fix.
3. For another seven days, post a fresh `Progress: ...` or `进展：...` comment with a concrete update. Open a draft PR early and link the issue. Work awaiting review keeps its place. If you need to stop, say so on the issue.
4. Fork the repository, branch from `main` and keep one change per PR. Use `Fixes #123` in the PR description for a complete solution, or `Refs #123` for partial work. Explain how you tested it. AI assistance is welcome. Read, test and take responsibility for every change.

## Report a problem safely

Use the [forms](https://github.com/LoveMiku831/SpanCensus/issues/new/choose). Include a small **invented** example, versions, a command, the observed result and a hand-calculated expectation. Keep real sessions, prompts, tool output, private names, IDs, paths, keys and reports out of issues, commits and screenshots. [Report vulnerabilities privately](https://github.com/LoveMiku831/SpanCensus/security/advisories/new).

## Local checks

Use Python 3.11+ in a virtual environment.

```sh
python -m pip install -e ".[otel,dev,tokenizer,httpx]"
ruff format --check spancensus tests examples scripts
ruff check spancensus tests examples scripts
python -m unittest discover -s tests -v
python -m spancensus examples/agent.jsonl --baseline examples/baseline.json --names --html report.html --max-growth 600
```

Run the SDK tests with the optional dependency installed. Without it, four integration tests skip. No model credentials are needed.

For a reporting change, open the generated file offline. With Playwright and Chromium or Chrome installed, run `python -m scripts.check_report` from the project root. CI runs these checks on Python 3.12. They exercise three screen sizes, cross-trace navigation, JSON export and incomplete data. Two runs with different private labels must produce identical summary text and PNGs. Keep log values out of the summary except for aggregate numbers. The CLI and the generated HTML need no browser automation dependencies.

Open **Detailed report** to inspect the full tree. Test the Chinese switch, filter to overlapping spans, follow the response link, collapse and restore a branch, export JSON and compare the totals with the terminal. Check a narrow window as well as desktop.

For a replay change, run `python -m spancensus examples/requests.jsonl --names --html report-replay.html --max-replay 3023`. In the default byte mode a limit of 3022 must fail. Check that the slider at zero covers all repeats and the largest cap covers none. Click a result and a request cell to verify their ledger entries. Preserve both observed and inferred cases and never include raw request bodies in a report.

## Reviewing accounting changes

- Document the source field semantics and whether new counts are additive or subsets.
- Include both an overlap and a counterexample that must stay counted. Shuffle records and verify the same result.
- Preserve the three-way partition for every row. Keep distinct calls separate when identity is uncertain. Document any new rule in [the accounting guide](docs/accounting.md).
- Keep raw prompts, tool arguments, response bodies and provider request IDs out of fixtures and reports. Keep the CLI free of runtime dependencies.
- Update both readmes and the [English](docs/guide.md) and [Chinese](docs/guide.zh-CN.md) guides for public options or behavioral changes. Keep the built-in example consistent with `examples/requests.jsonl`.

## Maintenance

### Review and ownership

- `help wanted` is reserved for the community, even before a claim. Maintainers can assign themselves separate `maintainer` issues for release work, design and urgent fixes. Document unavoidable overlaps and coordinate before changing scope.
- [Daily queue](https://github.com/LoveMiku831/SpanCensus/actions/workflows/community.yml) runs at 01:17 UTC. It lists open PRs, including drafts, and highlights claims. It never posts, assigns, merges or releases work. Run `python -I -S scripts/community.py` to read the public queue locally.
- Confirm the first claim, assign the commenter and add `claimed`. Ignore quoted, edited or bot commands. After seven days without progress, check recent comments, linked work and drafts manually. Only after release is confirmed should the owner post `Open for claims` as a standalone comment and clear the assignment and `claimed`. Keep `help wanted` so the task returns to the list.
- Review the diff against the acceptance checks, privacy rules, CI and unresolved feedback. Give concrete feedback and keep the claim while review is pending. Major refactors need the repository owner's approval **before** implementation.

### CI and releases

CI runs on pushes to main, pull requests and a weekly schedule (Monday at 03:17 UTC) on Python 3.11–3.14. It installs the latest compatible OpenTelemetry SDK. For an upstream failure, rerun CI manually, reduce any incompatibility to a synthetic regression case, and verify it against the SDK before changing a rule. Test a built wheel outside the checkout before tagging a release.

Check [recorded workload validation](docs/validation.md) when changing an adapter. Preserve the existing evidence when adding new validation results. Never check in a local rollout, a third-party recording, or its generated report.
