"""Hosted browser check of both offline evidence and the bounded Python endpoint."""

import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

if os.getenv("RUNNER_ENVIRONMENT") != "github-hosted":
    raise SystemExit("Hosted browser checks only")
root = Path("playground/web/public/recovery/index.html").resolve().as_uri()
site = "http://127.0.0.1:8791"
with sync_playwright() as driver:
    browser = driver.chromium.launch()
    for url, width in [(root, 390), (site + "/playground/recovery/index.html", 1300)]:
        page = browser.new_page(viewport={"width": width, "height": 880})
        errors = []
        page.on("pageerror", lambda err, bucket=errors: bucket.append(str(err)))
        page.goto(url)
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        expect(page.locator("#comparison .lost")).to_have_text("Lost")
        page.locator("#edits").select_option("note")
        expect(page.locator("#verdict")).to_contain_text("Weekend shop” → Split")
        page.locator("#run").click()
        expect(page.locator("#run")).to_have_text("Preview the repair")
        if url != root:
            expect(page.locator("#mode")).to_contain_text("Live Python")
            for suffix in ["?scenario=evil", "?scenario=copy&scenario=split", "?other=file"]:
                assert page.request.get(site + "/api/duplicate-import" + suffix).status == 422
        page.locator("#run").click()
        expect(page.locator("#balance")).to_have_text("$70.00")
        expect(page.locator("#ledger")).to_contain_text("Weekend shop")
        page.screenshot(path=f"replay-{width}.png", full_page=True)
        page.locator("#undo").click()
        expect(page.locator("#balance")).to_have_text("$40.00")
        page.locator("#order").select_option("last")
        expect(page.locator("#comparison > div").nth(1).locator("span").nth(1)).to_have_text("Lost")
        for case in ["missing", "conflict", "copy"]:
            page.locator("#scenario").select_option(case)
            page.locator("#run").click()
            expect(page.locator("#verdict")).to_contain_text("Hold")
            expect(page.locator("#run")).to_be_hidden()
        page.locator("#engineer").click()
        with page.expect_download() as d:
            page.locator("#save").click()
        assert d.value.suggested_filename == "snapshot.json"
        assert not errors, errors
        page.close()
    browser.close()
