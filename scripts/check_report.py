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

    def view(result, *, demo=False):
        page = context.new_page()
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.set_default_timeout(5000)
        page.set_content(render_html(result, demo=demo))
        assert page.locator("#brief").is_visible(), errors
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        return page

    def visible(page, selector):
        pos = page.locator(selector).bounding_box()
        assert pos and pos["y"] >= 60 and pos["y"] < height, pos

    original = audit(fixture("requests.jsonl"))
    p = view(original, demo=True)
    assert not p.locator("#rows tr").count()
    p.click("#previewCard")
    assert p.locator("#cardPreview").is_visible()
    assert p.locator("#summaryCard").evaluate("e => e.scrollWidth <= e.clientWidth")
    text = p.input_value("#cardText")
    assert "合成示例" in text and "17.8%" in text and "3,023" in text
    assert "search_code" not in text and "review-model" not in text
    with p.expect_download() as event:
        p.click("#saveCard")
    png = event.value.path().read_bytes()
    assert png.startswith(b"\x89PNG")
    assert int.from_bytes(png[16:20]) == 1200 and int.from_bytes(png[20:24]) == 630
    p.keyboard.press("Escape")
    assert not p.locator("#summaryCard").is_visible()
    assert not p.locator("#rows tr").count()
    p.click("#explainFigures")
    assert p.locator("#definitions").is_visible()
    p.click("#explainFigures")
    assert "17.8%" in p.inner_text(".finding")
    assert "61.8%" in p.inner_text(".suggestion")
    assert p.input_value("#keep") == "128"
    p.click(".calculation summary")
    assert p.inner_text("#cut") == "973"
    assert "16,027" in p.inner_text("#math")
    assert "139–973" in p.inner_text("#cacheRange")
    p.locator("#keep").press("Home")
    assert p.inner_text("#cut") == "1,869"
    p.click("#lang")
    assert "15,131" in p.inner_text("#math")
    p.locator("#keep").press("End")
    assert p.inner_text("#cut") == "0"
    p.click("#lang")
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
    p.click("#previewCard")
    assert "Synthetic example" in p.input_value("#cardText")
    p.click("#copyCard")
    p.wait_for_function("document.querySelector('#cardStatus').textContent.length > 0")
    p.click("#dismissCard")
    with p.expect_download() as event:
        p.click("#download")
    assert json.loads(event.value.path().read_text()) == original
    p.close()

    events = []
    with LiveTracker(on_event=events.append) as tracker:
        demo(tracker)
    p = view(audit(load_run(io.StringIO(json.dumps(events)))))
    assert "3 轮" in p.inner_text(".suggestion")
    p.click("#previewCard")
    assert "3 轮" in p.input_value("#cardText") and "无法单独" in p.input_value("#cardText")
    p.click("#dismissCard")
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
    p.click("#previewCard")
    assert "+600" in p.input_value("#cardText") and "gateway.chat" not in p.input_value("#cardText")
    p.click("#dismissCard")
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

    # The breakdown must account for sources beyond the five initially shown.
    many = [
        {"role": "tool", "tool_call_id": str(i), "name": f"read_{i}", "content": "text" * i}
        for i in range(1, 8)
    ]
    history = load_requests(
        (
            dict(
                session_id="test",
                request_id=str(i),
                messages=many,
                usage={"input_tokens": i * 100, "output_tokens": 5},
            )
            for i in (1, 2)
        ),
        names=True,
    )
    p = view(audit(history))
    p.locator(".ranking").last.locator(".rank").first.click()
    assert "28" in p.inner_text("#detail .origin")
    assert p.locator(".sources button:visible").count() == 5
    p.click(".sources summary")
    assert p.locator(".sources button:visible").count() == 7
    p.locator(".sources button").last.click()
    assert "read_1" in p.inner_text("#replay .located")
    assert p.locator(".currentCell").get_attribute("title").startswith("#2 ")
    p.close()

    for key in ("codex.jsonl", "claude.jsonl"):
        p = view(audit(fixture(key)))
        assert "推算" in p.inner_text(".finding")
        p.close()

    # Equal text does not prove that unmeasured images were equal.
    mixed = load_requests(
        dict(
            session_id="mixed",
            request_id=str(i),
            messages=[
                {
                    "role": "tool",
                    "tool_call_id": "result",
                    "content": [
                        {"type": "text", "text": "ABCD" * 10},
                        {"type": "image", "data": f"synthetic-{i}"},
                    ],
                }
            ],
            usage={"input_tokens": 100, "output_tokens": 5},
        )
        for i in range(3)
    )
    partial = audit(mixed)
    assert partial["replay"]["summary"]["partial_results"] == 3
    assert partial["replay"]["summary"]["repeat_tokens"] == 20
    p = view(partial)
    assert "部分内容未计量" in p.inner_text("#brief")
    assert not p.locator("#keep").count()
    assert "6.7%" not in p.inner_text(".finding")
    assert "同一份结果" not in p.inner_text(".suggestion")
    p.click("#previewCard")
    assert "6.7%" not in p.input_value("#cardText")
    p.close()

    for inp, out, expected in [(None, 12, "无法确认"), (0, 0, "为零"), (0, 20, "生成")]:
        p = view(audit(span(inp, out, "label <note> & quotes")))
        assert expected in p.inner_text(".finding")
        assert not p.locator("note").count()
        p.click(".primary")
        if inp is None:
            assert not p.locator("#previewCard").count()
            assert "待复核" in p.inner_text("#detail")
        p.close()
    p = view(audit(span(100, 20), baseline=span(None, 20)))
    assert not p.locator("#previewCard").count()
    assert "先核对" in p.inner_text(".finding h2")
    assert "检查对比" in p.inner_text(".suggestion")
    p.close()

    p = view(audit(span(100, 20, "x <note>"), baseline=span(10, 20, "x <note>")))
    assert "x <note>" in p.inner_text(".suggestion")
    assert not p.locator("note").count()
    # Changing only a private label must never change the exported text or pixels.
    p.click("#previewCard")
    text = p.input_value("#cardText")
    pixels = p.locator("#cardPreview").evaluate("e => e.toDataURL()")
    assert "x <note>" not in text
    p.close()
    p = view(audit(span(100, 20, "another label"), baseline=span(10, 20, "another label")))
    p.click("#previewCard")
    assert text == p.input_value("#cardText")
    assert pixels == p.locator("#cardPreview").evaluate("e => e.toDataURL()")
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
        browser = pw.chromium.launch(
            executable_path=shutil.which("chromium")
            or shutil.which("google-chrome")
            or shutil.which("chrome")
        )
        for size in [(1366, 768), (390, 844), (320, 640)]:
            run(browser, *size)
            print("Checks passed at", size)
        browser.close()
