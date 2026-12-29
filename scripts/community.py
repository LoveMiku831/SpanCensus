"""Read-only GitHub triage. Output only issue/PR numbers and fixed status text."""

import json
import os
import re
from datetime import UTC, datetime, timedelta
from urllib.request import HTTPRedirectHandler, Request, build_opener

WINDOW = timedelta(days=7)
CLAIMS = {"i'd like to take this", "我来认领"}
PROGRESS = re.compile(r"^(?:progress|进展)[:：]\s*\S", re.IGNORECASE)
REFERENCE = re.compile(
    r"\b(?:refs?|close[sd]?|fix(?:es|ed)?|resolve[sd]?)\s+#([1-9]\d{0,9})\b", re.I
)


def reservation(issue, comments, now):
    """Comments are in creation order. Never infer consent from an edit or a bystander."""
    claimant = since = None
    for comment in comments:
        user = comment.get("user") or {}
        if user.get("type") != "User" or not user.get("login"):
            continue
        text = (comment.get("body") or "").strip().casefold()
        author = user["login"].casefold()
        created = datetime.fromisoformat(comment["created_at"])
        if comment.get("updated_at", comment["created_at"]) != comment["created_at"]:
            continue
        if text == "open for claims" and comment.get("author_association") == "OWNER":
            claimant = since = None
        elif text in CLAIMS and not claimant:
            claimant, since = author, created
        elif author == claimant and PROGRESS.match(text):
            since = created

    assigned = {a["login"].casefold() for a in issue["assignees"]}
    marked = any(label["name"] == "claimed" for label in issue["labels"])
    if not claimant:
        if assigned or marked or comments:
            return "Check discussion and assignment"
        return "No visible claim"
    if assigned and assigned != {claimant}:
        return "Resolve assignment conflict"
    if now - since >= WINDOW:
        return "7 days elapsed · check work before release"
    if not assigned or not marked:
        return "Confirm claim and assignment"
    return "Reserved"


def summary(issues, pulls, get_comments, now, repo="LoveMiku831/SpanCensus"):
    """Link hints only. A manual link, review or draft may still protect a reservation."""
    linked = {int(n) for p in pulls for n in REFERENCE.findall(p.get("body") or "")}
    base = f"https://github.com/{repo}"
    lines = [
        "## Community review",
        "",
        "Check the discussion, linked work and drafts before changing any assignment.",
        "Only local references such as `Fixes #123` and `Refs #123` in PR descriptions are detected.",
        "",
        "### Pull requests",
        "",
    ]
    for pull in pulls:
        state = "Draft" if pull["draft"] else "Review code, checks and feedback"
        n = int(pull["number"])
        lines.append(f"- [#{n}]({base}/pull/{n}) · {state}")
    if not pulls:
        lines.append("No open pull requests.")
    lines.extend(["", "### Issues", ""])
    rows = []
    for issue in issues:
        if "pull_request" in issue:
            continue
        number = int(issue["number"])
        labels = {label["name"] for label in issue["labels"]}
        if "maintainer" in labels:
            status = "Maintainer work"
        elif number in linked:
            status = "Check linked PR · keep reserved"
        elif labels & {"help wanted", "claimed"}:
            comments = get_comments(number) if issue["comments"] else []
            status = reservation(issue, comments, now)
        else:
            status = "Triage report"
        rows.append(f"- [#{number}]({base}/issues/{number}) · {status}")
    lines.extend(rows or ["No open issues."])
    return "\n".join(lines)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def main():
    repo = os.environ.get("GITHUB_REPOSITORY", "LoveMiku831/SpanCensus")
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise ValueError("Expected owner/repo")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "SpanCensus-community"}
    if token := os.getenv("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    http = build_opener(NoRedirect)

    def fetch(path):
        result = []
        page = 1
        while True:
            url = f"https://api.github.com/repos/{repo}/{path}?per_page=100&page={page}"
            with http.open(Request(url, headers=headers), timeout=20) as response:
                batch = json.load(response)
            result.extend(batch)
            if len(batch) < 100:
                return result
            page += 1

    report = summary(
        fetch("issues"),
        fetch("pulls"),
        lambda number: fetch(f"issues/{number}/comments"),
        datetime.now(UTC),
        repo,
    )
    print(report)


if __name__ == "__main__":
    main()
