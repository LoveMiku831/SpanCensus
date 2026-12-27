"""Compare paired task outcomes and token counts exported by your own evaluation harness."""

import argparse
import json
import sys
from pathlib import Path


def _by_case(rows):
    cases = {}
    for row in rows:
        key = row.get("case") if isinstance(row, dict) else None
        if not isinstance(key, str) or not key.strip() or key in cases:
            raise ValueError("each case needs a unique nonempty string ID")
        if type(row.get("passed")) is not bool or any(
            type(row.get(k)) is not int or row[k] < 0 for k in ("input", "output")
        ):
            raise ValueError("expected a pass flag and nonnegative input and output counts")
        cases[key] = (row["passed"], row["input"], row["output"])
    return cases


def compare(before, after):
    old, new = _by_case(before), _by_case(after)
    if not old or old.keys() != new.keys():
        raise ValueError("both runs must contain the same nonempty set of cases")

    def totals(run):
        passed, inputs, outputs = map(sum, zip(*run.values(), strict=True))
        return {
            "passed": passed,
            "pass_rate": passed / len(run),
            "input": inputs,
            "output": outputs,
            "tokens": inputs + outputs,
        }

    baseline, candidate = totals(old), totals(new)
    return {
        "cases": len(old),
        "baseline": baseline,
        "candidate": candidate,
        "token_delta": candidate["tokens"] - baseline["tokens"],
        "regressions": sum(old[k][0] and not new[k][0] for k in old),
        "recoveries": sum(new[k][0] and not old[k][0] for k in old),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args(argv)

    def read(path):
        with path.open(encoding="utf-8-sig") as rows:
            for line in rows:
                if line.strip():
                    yield json.loads(line)

    try:
        result = compare(read(args.baseline), read(args.candidate))
    except (OSError, ValueError) as exc:
        parser.error(str(exc) if type(exc) is ValueError else "cannot read evaluation JSONL")
    print(json.dumps(result, indent=2))
    return int(result["regressions"] > 0)


if __name__ == "__main__":
    sys.exit(main())
