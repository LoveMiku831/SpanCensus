"""Counterfactual estimates and pre-send alerts, using metadata only."""

from collections.abc import Callable


def _limit(value):
    if type(value) is not int or value < 0:
        raise ValueError("expected a non-negative integer")
    return value


def plan_replay(report: dict, keep: int | None = None) -> dict:
    """Shorten later copies of the largest repeat contributor. Never change the audit."""
    if keep is not None:
        _limit(keep)
    replay = report.get("replay", {})
    if replay.get("mode") != "observed":
        return {"available": False, "reason": "full request snapshots or live capture required"}
    if any(
        row and (row["review"] or row["pending"] or not row["calls"])
        for row in (report["summary"], report.get("baseline"))
    ):
        return {"available": False, "reason": "resolve missing or provisional usage first"}
    totals = report["summary"]
    measured = replay["summary"]
    if any(measured[k] for k in ("partial_results", "unsupported_results", "excluded_calls")):
        return {"available": False, "reason": "incomplete tool text coverage"}
    if totals["overlap"] or measured["first_tokens"] + measured["repeat_tokens"] > totals["input"]:
        return {"available": False, "reason": "input attribution is ambiguous"}

    # Match the stable order used by the report, even when traces reuse local tool IDs.
    best = None
    largest = 0
    for i, trace in enumerate(report["traces"]):
        history = replay["traces"][trace["id"]]
        for j, result in enumerate(history["results"]):
            if result["repeat_tokens"] > largest:
                largest = result["repeat_tokens"]
                best = i, j, result, history
    if best is None:
        return {"available": False, "reason": "no repeated tool text"}
    i, j, result, history = best
    size = result["tokens"]
    keep = min(128, size // 2) if keep is None else min(size, keep)
    cut = size - keep
    first = result["ranges"][0][0]
    lower = upper = unknown = 0
    for start, end in result["ranges"]:
        for n in range(max(first + 1, start), end + 1):
            q = history["requests"][n - 1]
            cached = q["cache_read"]
            if cached is None:
                unknown += 1
                upper += cut
            else:
                # Bound the removed subset's overlap with cache reads in the original call.
                lower += max(0, cut - cached)
                upper += min(cut, q["input"] - cached)
    fewer = cut * result["repeat_calls"]
    return {
        "available": True,
        "trace_index": i,
        "result_index": j,
        "first_call": first,
        "repeat_calls": result["repeat_calls"],
        "tokens_per_copy": size,
        "keep": keep,
        "fewer_tokens": fewer,
        "projected_input": totals["input"] - fewer,
        "projected_repeats": measured["repeat_tokens"] - fewer,
        "uncached_min": lower,
        "uncached_max": upper,
        "unknown_cache_calls": unknown,
    }


class ReplayBudget:
    """Pass one instance per conversation to LiveTracker(on_event=...). Advisory only."""

    def __init__(self, limit: int, on_exceed: Callable[[dict], None] | None = None):
        self.limit = _limit(limit)
        if on_exceed is not None and not callable(on_exceed):
            raise TypeError("on_exceed must be callable")
        self.on_exceed = on_exceed
        self.used = 0
        self.partial = False
        self.exceeded = False

    def __call__(self, event: dict) -> None:
        if event["event"] != "request":
            return
        repeats = {(k, v) for action, k, v in event["moves"] if action in ("repeat", "returned")}
        for item in event["items"]:
            self.partial |= item["partial"]
            if (item["tool"], item["version"]) in repeats:
                self.used += item["tokens"]
        if not self.exceeded and self.used > self.limit:
            self.exceeded = True
            if self.on_exceed is not None:
                self.on_exceed(
                    dict(
                        request=event["number"],
                        used=self.used,
                        limit=self.limit,
                        partial=self.partial,
                    )
                )
