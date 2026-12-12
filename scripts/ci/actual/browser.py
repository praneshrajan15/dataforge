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
        expect(page.locator("#scenario")).to_have_value("payee")
        for order in ("first", "last"):
            page.locator("#order").select_option(order)
            table = page.locator("#observed tbody tr")
            expect(table).to_have_count(7)
            expect(table.nth(3).locator("td")).to_have_text(
                ["Orchard Market", "Corner Store", "Corner Store"]
            )
            expect(table.last.locator("td")).to_have_text(["Orchard Market"] * 3)
            expect(page.locator("#observed-order")).to_contain_text(
                "Split" if order == "first" else "Annotated"
            )
            expect(page.locator("#legacy")).to_contain_text("Corner Store")
            expect(page.locator("#current")).to_contain_text("Orchard Market")
            page.locator("#run").click()
            expect(page.locator("#run")).to_have_text("Preview the repair")
            if url != root:
                expect(page.locator("#mode")).to_contain_text("Live Python")
            page.locator("#run").click()
            expect(page.locator("#balance")).to_have_text("$70.00")
            expect(page.locator("#ledger .entry")).to_have_count(1)
            expect(page.locator("#ledger .entry b").first).to_have_text("Orchard Market")
            expect(page.locator("#ledger")).to_contain_text("both split lines · Orchard Market")
            for field in ("Corner Store", "Food $20.00", "General $10.00", "Weekend shop"):
                expect(page.locator("#ledger")).to_contain_text(field)
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            if order == "first":
                page.screenshot(path=f"replay-payee-{width}.png", full_page=True)
            page.locator("#undo").click()
            expect(page.locator("#balance")).to_have_text("$40.00")
            expect(page.locator("#ledger .entry")).to_have_count(2)
        for case, reason in [
            ("payee_conflict", "different payee"),
            ("payee_rename", "payee ID"),
            ("payee_unconfirmed", "no editor record"),
            ("payee_line", "General line may have its own payee"),
        ]:
            page.locator("#scenario").select_option(case)
            page.locator("#run").click()
            expect(page.locator("#verdict")).to_contain_text("Hold")
            expect(page.locator("#verdict")).to_contain_text(reason)
            expect(page.locator("#run")).to_be_hidden()
            expect(page.locator("#balance")).to_have_text("$40.00")
            if url != root:
                expect(page.locator("#mode")).to_contain_text("Live Python")
        page.locator("#scenario").select_option("split")
        page.locator("#order").select_option("first")
        expect(page.locator("#scope")).to_be_hidden()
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
