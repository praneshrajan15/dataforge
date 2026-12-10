import { expect, test } from "@playwright/test";

test.skip(!process.env.DATAFORGE_DOCS_TEST, "Requires the bundled MkDocs site");

test("Azure docs home opens the product mission and exposes the decision link", async ({ page }) => {
  const response = await page.goto("/docs/");
  expect(response?.status()).toBe(200);
  await page.locator("article").getByRole("link", { name: "product mission", exact: true }).click();
  await expect(page).toHaveURL(/\/docs\/mission\/$/);
  await expect(page.getByRole("heading", { name: "Product mission", level: 1 })).toBeVisible();
  await expect(page.getByRole("link", { name: "Product decision requirements" })).toHaveAttribute(
    "href",
    /^https:\/\/github\.com\/praneshrajan15\/dataforge\/blob\/main\/PRODUCT\.md#product-decisions$/i,
  );
});
