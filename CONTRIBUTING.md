# Contributing

A useful issue starts with a small trace and a hand-calculated expected result. Include the instrumentation and version, the relevant operation names, the command and the observed summary. Use invented IDs and data. Do not attach production traces, chat logs, secrets or identifying span names.

## Local checks

Use Python 3.11+ in a virtual environment.

```sh
python -m pip install -e ".[otel,dev]"
ruff format --check spancensus tests examples
ruff check spancensus tests examples
python -m unittest discover -s tests -v
python -m spancensus examples/agent.jsonl --baseline examples/baseline.json --names --html report.html --max-growth 600
```

Run the SDK tests with the optional dependency installed. Without it, four integration tests skip. No model credentials are needed.

For a reporting change, open the generated file offline. Test the Chinese switch, filter to overlapping spans, follow the response link, collapse and restore a branch, export JSON and compare the totals with the terminal. Check a narrow window as well as desktop.

## Reviewing accounting changes

- Document the source field semantics and whether new counts are additive or subsets.
- Include both an overlap and a counterexample that must stay counted. Shuffle records and verify the same result.
- Preserve the three-way partition for every row. Keep distinct calls separate when identity is uncertain. Document any new rule in [the accounting guide](docs/accounting.md).
- Keep raw prompts, tool arguments, response bodies and provider request IDs out of fixtures and reports. Keep the CLI free of runtime dependencies.
- Update both readmes for public options or behavioral changes.

## Maintenance

CI runs on pushes to main, pull requests and a weekly schedule (Monday at 03:17 UTC) on Python 3.11–3.14. It installs the latest compatible OpenTelemetry SDK. For an upstream failure, rerun CI manually, reduce any incompatibility to a synthetic regression case, and verify it against the SDK before changing a rule. Test a built wheel outside the checkout before tagging a release.

The next priorities are sanitized exports from independent instrumentations, a compatibility matrix based on those fixtures, and optional comparisons to independent provider usage records. Changes to how tokens are counted take precedence over extra visualization features.
