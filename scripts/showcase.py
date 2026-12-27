"""Build a static, synthetic-only demo. No session path or arbitrary report input."""

import argparse
import io
import json
from pathlib import Path

from examples.live import demo
from spancensus import LiveTracker, audit, load_requests, load_run
from spancensus.demo import requests
from spancensus.report import render_html

ROOT = Path(__file__).resolve().parents[1]
PAGES = {
    "index.html": ("Reused input", "重复输入"),
    "loop.html": ("Tool loop", "工具循环"),
    "baseline.html": ("Compare", "用量对比"),
}
REPO = "https://github.com/LoveMiku831/SpanCensus"
SITE = "https://lovemiku831.github.io/SpanCensus/"


def samples():
    def fixture(name):
        with (ROOT / "examples" / name).open(encoding="utf8") as stream:
            return load_run(stream, names=True)

    events = []
    with LiveTracker(on_event=events.append) as tracker:
        demo(tracker)
    # Synthetic, fixed timestamps make release builds reproducible.
    for event in events:
        event["us"] = event["seq"] * 1000
    return {
        "index.html": audit(load_requests(requests(), names=True)),
        "loop.html": audit(load_run(io.StringIO(json.dumps(events)))),
        "baseline.html": audit(fixture("agent.jsonl"), baseline=fixture("baseline.json")),
    }


def build(folder: Path):
    folder.mkdir(parents=True, exist_ok=False)
    (folder / ".nojekyll").touch()
    for page, result in samples().items():
        title = PAGES[page][0] + " · SpanCensus"
        meta = f"""<title>{title}</title>
    <meta name="description" content="See where agent tokens go. Try three synthetic reports without sharing a log." />
    <meta property="og:title" content="{title}" />
    <meta property="og:description" content="Follow tool results across calls, test shorter inputs and check repeat loops." />
    <meta property="og:url" content="{SITE}{page}" />
    <meta property="og:image" content="{SITE}preview.png" />
    <meta name="twitter:card" content="summary_large_image" />
    <meta name="referrer" content="no-referrer" />"""
        links = []
        for name, (en, zh) in PAGES.items():
            active = ' aria-current="page"' if name == page else ""
            links.append(
                f'<a data-page="{name}" data-en="{en}" data-zh="{zh}" href="{name}"{active}>{en}</a>'
            )
        links.append(f'<a href="{REPO}" rel="noreferrer">GitHub &#8599;</a>')
        nav = '<nav id="examples" aria-label="Examples">' + "".join(links) + "</nav>"
        doc = render_html(result, demo=True)
        doc = doc.replace("<title>Token reconciliation • SpanCensus</title>", meta, 1)
        marker = '<main class="wrap">'
        doc = doc.replace(marker, marker + nav, 1)
        if 'id="examples"' not in doc or 'property="og:title"' not in doc:
            raise ValueError("report template changed")
        (folder / page).write_text(doc, encoding="utf8", newline="\n")
    (folder / "preview.png").write_bytes((ROOT / "docs" / "summary.png").read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_directory", type=Path)
    build(parser.parse_args().new_directory)
