// The checks on the work: a first piece sent back and mended, on a leader's phone.
import { expect, test, type Page } from "@playwright/test";

const button = (page: Page, name: string | RegExp) => page.getByRole("button", { name, exact: typeof name === "string" });

test("a leader sends a first piece back, and can't take the pieces in until it is right", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/dashboard/?order=1");
  await page.getByLabel("Phone number").fill("9000000001");
  await page.getByLabel("Password").fill("paaludar-demo");
  await button(page, "Sign in").click();
  const panel = page.getByRole("complementary", { name: "Pushpa" }), dialog = page.getByRole("dialog").last();
  await button(page, /^Pushpa /).click();
  await button(page, "Check her first piece").click();
  await dialog.getByLabel("Is it right?").selectOption("1");
  await dialog.getByLabel("What to fix, if anything").fill("Handle too short");
  await button(page, "Record check").click();
  await expect(panel).toContainText("Handle too short");
  await button(page, "Record her handover").click();
  await dialog.getByLabel("Pieces handed in").fill("5");
  await dialog.getByLabel("Passed your check").fill("5");
  await button(page, "Record handover").click();
  await expect(page.getByRole("alert")).toContainText("Handle too short");
  await button(page, "Cancel").click();
  await button(page, "Check her first piece again").click();
  await dialog.getByLabel("Is it right?").selectOption("0");
  await button(page, "Record check").click();
  await expect(button(page, "Look at a few of her pieces")).toBeVisible();
  await button(page, "Close").click();
  await button(page, "Labels for the bundles").click();
  await expect(page.getByRole("dialog").getByText("1-01-M10")).toBeVisible();
  await page.emulateMedia({ media: "print" }); // the sheet that comes out of the printer
  await expect(page.locator(".print-sheet").getByText("1-01-M10")).toBeVisible();
  await expect(page.getByRole("dialog")).toBeHidden();
});
