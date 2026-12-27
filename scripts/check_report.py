"""Optional offline UI checks. Run from the SpanCensus project root with Playwright and Chromium."""

import io
import json
import shutil
from pathlib import Path

from playwright.sync_api import sync_playwright

from examples.live import demo
from spancensus import LiveTracker, Span, audit, load_requests, load_run
from spancensus.report import render_html


def fixture(key):
    with Path("examples", key).open(encoding="utf-8") as f:
        return load_run(f, names=True)


def span(inp, out, name="model"):
    return [Span("a" * 32, "b" * 16, None, "chat", name, 0, 0, inp, out)]


def many_calls():
    # Tool id and request number alone do not identify a result across traces.
    for session in (1, 2):
        for num in range(1, 21):
            carry = num >= 14
            rows = [{"role": "user", "content": "Example"}]
            if carry:
                rows.append(
                    {
                        "role": "tool",
                        "tool_call_id": "result",
                        "name": "look",
                        "content": "text" * session * 5,
                    }
                )
            yield dict(
                session_id=str(session),
                request_id=str(num),
                messages=rows,
                usage={"input_tokens": 100 + session * num, "output_tokens": 10},
            )


def run(browser, width, height):
    errors = []
    context = browser.new_context(
        locale="zh-CN", viewport={"width": width, "height": height}, offline=True
    )

    def view(result):
        page = context.new_page()
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.set_default_timeout(5000)
        page.set_content(render_html(result))
        assert page.locator("#brief").is_visible(), errors
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        return page

    def visible(page, selector):
        pos = page.locator(selector).bounding_box()
        assert pos and pos["y"] >= 60 and pos["y"] < height, pos

    original = audit(fixture("requests.jsonl"))
    p = view(original)
    assert not p.locator("#rows tr").count()
    p.click("#explainFigures")
    assert p.locator("#definitions").is_visible()
    p.click("#explainFigures")
    assert "17.8%" in p.inner_text(".finding")
    assert "61.8%" in p.inner_text(".suggestion")
    p.click(".primary")
    assert "search_code" in p.inner_text("#replay .located")
    p.locator(".located .prev").first.click()
    visible(p, "#detail")
    assert "267" in p.inner_text("#detail .sources")
    p.click("#briefBtn")
    p.locator(".ranking").last.locator(".rank").first.click()
    assert "701" in p.inner_text("#detail .origin")
    assert p.locator("#detail .sources button").count() == 3
    p.locator(".sources button").first.click()
    assert p.locator(".currentCell").get_attribute("title").startswith("#4 ")
    p.locator("#cap").press("Home")
    assert p.inner_text("#reduction") == "3,023"
    p.locator("#cap").press("End")
    assert p.inner_text("#reduction") == "0"
    p.click("#lang")
    assert p.inner_text("#briefBtn") == "Overview"
    p.click("#briefBtn")
    assert "17.8%" in p.inner_text(".finding")
    with p.expect_download() as event:
        p.click("#download")
    assert json.loads(event.value.path().read_text()) == original
    p.close()

    events = []
    with LiveTracker(on_event=events.append) as tracker:
        demo(tracker)
    p = view(audit(load_run(io.StringIO(json.dumps(events)))))
    assert "3 轮" in p.inner_text(".suggestion")
    p.click(".primary")
    assert p.locator('[data-rule="loop"]').get_attribute("aria-pressed") == "true"
    p.locator("#behavior .located button").first.click()
    assert "#11" in p.inner_text("#rows tr.selected")
    visible(p, "#detail")
    if width <= 970:
        p.click("#toRow")
        visible(p, "tr.selected")
    p.close()

    p = view(audit(fixture("agent.jsonl"), baseline=fixture("baseline.json")))
    assert "600" in p.inner_text(".finding h2")
    assert "gateway.chat" in p.inner_text(".suggestion")
    p.click(".primary")
    assert p.locator(".groups").get_attribute("open") is not None
    p.click("#briefBtn")
    p.locator(".rank").filter(has_text="sdk.chat").click()
    assert p.locator("#rows tr").count() == 4
    p.click("#jump")
    assert "gateway.chat" in p.inner_text("tr.selected")
    p.fill("#query", "run.tests")
    assert p.locator("#rows tr").count() == 1
    p.click("#expand")
    p.locator(".fold[aria-expanded]").first.click()
    assert p.locator("#rows tr").count() == 1
    p.click("#expand")
    assert p.locator("#rows tr").count() == 8
    p.close()

    p = view(audit(load_requests(many_calls(), names=True)))
    p.locator(".rank").first.click()
    assert p.locator("#pick").input_value() == "1"
    assert p.locator(".located [data-req].new").get_attribute("title").startswith("#14 ")
    p.locator("#prev").click()
    p.locator("#next").click()
    p.click("#briefBtn")
    p.locator(".ranking").last.locator(".rank").first.click()
    assert "第 20 次" in p.inner_text("#detail")
    p.locator(".sources button").first.click()
    assert p.locator(".currentCell").get_attribute("title").startswith("#20 ")
    p.close()

    for key in ("codex.jsonl", "claude.jsonl"):
        p = view(audit(fixture(key)))
        assert "推算" in p.inner_text(".finding")
        p.close()

    for inp, out, expected in [(None, 12, "无法确认"), (0, 0, "为零"), (0, 20, "生成")]:
        p = view(audit(span(inp, out, "label <note> & quotes")))
        assert expected in p.inner_text(".finding")
        assert not p.locator("note").count()
        p.click(".primary")
        if inp is None:
            assert "待复核" in p.inner_text("#detail")
        p.close()
    p = view(audit(span(100, 20), baseline=span(None, 20)))
    assert "先核对" in p.inner_text(".finding h2")
    assert "检查对比" in p.inner_text(".suggestion")
    p.close()

    p = view(audit(span(100, 20, "x <note>"), baseline=span(10, 20, "x <note>")))
    assert "x <note>" in p.inner_text(".suggestion")
    assert not p.locator("note").count()
    p.close()

    p = view(audit(fixture("agent.jsonl")))
    p.click("#fullBtn")
    assert "14,700" in p.inner_text("#overview")
    p.click("#briefBtn")
    p.click(".primary")
    assert p.locator('[data-mode="overlap"]').get_attribute("aria-pressed") == "true"
    p.close()
    context.close()
    assert not errors, errors


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        for size in [(1366, 768), (390, 844)]:
            run(browser, *size)
            print("Checks passed at", size)
        browser.close()
