import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

// These routes are served by FastAPI in the same-origin container.
test.skip(!process.env.DATAFORGE_PLAYGROUND_TEST_URL, "Needs the Playground API");

test("preserve a surviving payment, restore the preview and challenge the evidence", async ({ page }, info) => {
  await page.goto("/playground/guardrail");
  const entry = page.getByRole("link", { name: /Financial repair/ });
  await expect(entry).toHaveAttribute("target", "_blank");
  const href = await entry.getAttribute("href");
  expect(href).toBe("/playground/financial-repair");
  const response = await page.goto(href!);
  expect(response?.headers()["content-security-policy"]).toContain("form-action 'none'");
  await expect(page.locator("input, form, script")).toHaveCount(0);
  const table = page.getByRole("table");
  const click = (name: string) => page.getByRole("link", { name, exact: true }).click();
  const inspect = async (name: string) => {
    await page.screenshot({ path: `financial-screens/${info.project.name}-${name}.png`, fullPage: true });
    const { violations } = await new AxeBuilder({ page }).analyze();
    expect(violations).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  };

  await expect(table.locator("tfoot")).toHaveText(/₹100.00₹0.00/);
  await inspect("start");
  await click("Cancel ₹90 settlement");
  await expect(table.locator("tbody td")).toHaveText(["₹84.75", "₹74.75", "₹15.25", "₹15.25"]);
  await click("Run DataForge");
  await expect(table.locator("tbody td")).toHaveText(["₹74.75", "₹84.75", "₹15.25", "₹5.25"]);
  await expect(table.locator("tfoot td")).toHaveText(["₹90.00", "₹90.00"]);
  await inspect("repair");
  await click("Preview repair");
  await expect(page.locator("#heading")).toHaveText("Preview verified");
  await click("Restore original");
  await expect(table.locator("tbody td")).toHaveText(["₹84.75", "₹74.75", "₹5.25", "₹15.25"]);
  await click("Remove term");
  await expect(page.locator("#heading")).toHaveText("Hold · 1,001 valid splits");
  await expect(page.getByRole("link", { name: "Preview repair" })).toHaveCount(0);
  await expect(table.locator("tfoot td")).toHaveText(["₹90.00", "₹90.00"]);
  await expect(table.locator("tbody td")).toHaveText(["₹74.75", "₹84.75", "₹15.25", "₹5.25"]);
  await inspect("hold");
  await page.setViewportSize({ width: 320, height: 640 });
  await click("Term 1");
  await expect(page.locator("#heading")).toContainText("Confirmed");
  await expect(table.locator("tbody td")).toHaveText(["₹74.75", "₹74.75", "₹15.25", "₹15.25"]);
  await page.getByText("Inspect recovery and the blocked request").click();
  await expect(page.getByText("Release blocked.")).toBeVisible();
  await inspect("narrow");
  await click("Term 2");
  await expect(page.getByRole("link", { name: "Preview repair" })).toBeVisible();
});

test("fixed read-only inputs and an independently rechecked preview", async ({ request }) => {
  const url = "/api/payment-schedule";
  const response = await request.get(url);
  expect(response.ok()).toBe(true);
  const result = await response.json();
  expect(result.decision.status).toBe("repair");
  expect(result.decision.snapshot_sha256).toEqual(result.restored_sha256);
  expect(result.preview_check.status).toBe("confirmed");
  expect(result.preview.payments).toEqual(result.snapshot.payments);
  const held = await (await request.get(url + "?evidence=missing")).json();
  expect(held.decision.witnesses).toHaveLength(2);
  expect(held.decision.changes).toEqual([]);
  expect(held.preview).toBeNull();
  for (const param of ["evidence=other", "evidence=first&evidence=second", "invoice=other"]) {
    expect((await request.get(url + "?" + param)).status()).toBe(422);
  }
  expect((await request.get("/playground/financial-repair?step=preview&evidence=missing")).status()).toBe(409);
  expect((await request.post(url, { data: {} })).status()).toBe(405);
});

test("offline replay is navigable without a server or scripts", async ({ page, context }) => {
  const { pathToFileURL } = await import("node:url");
  const file = pathToFileURL(`${process.env.RUNNER_TEMP}/financial-replay/index.html`);
  await context.setOffline(true);
  await page.goto(file.href);
  const click = (name: string) => page.getByRole("link", { name, exact: true }).click();
  await expect(page.getByText(/Offline replay/)).toBeVisible();
  await click("Cancel ₹90 settlement");
  await click("View recorded decision");
  await expect(page.getByText(/Recorded DataForge decision/)).toBeVisible();
  await click("Preview repair");
  await click("Restore original");
  await expect(page.locator("#heading")).toHaveText("Original schedule restored");
  await click("Remove term");
  await expect(page.locator("#heading")).toHaveText("Hold · 1,001 valid splits");
  await expect(page.getByRole("link", { name: "Preview repair" })).toHaveCount(0);
  await click("Term 1");
  await expect(page.locator("#heading")).toHaveText("Confirmed · no change");
  await click("Term 2");
  await click("View decision JSON ↗");
  await expect(page.locator("body")).toContainText('"status": "repair"');
  expect(new URL(page.url()).protocol).toBe("file:");
});
