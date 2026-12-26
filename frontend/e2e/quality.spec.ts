// The checks on the work: a first piece sent back and mended, on a leader's phone.
import type { Page } from "@playwright/test";
import { expect, test } from "./words";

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

test("the receipt starts from every good piece the order has room for", async ({ page }) => {
  // The real screen on a changed answer: two groups, one with more good pieces than its share.
  let others = 700;
  await page.route(/\/dashboard\/federation\?/, async (route) => {
    const answer = await route.fetch(), v = await answer.json();
    const [first, second] = v.groups;
    Object.assign(first, { share: 270, passed: 290, delivery: null, stage: { ...first.stage, stage: "receipt", who: "federation" } });
    Object.assign(second, { share: others, delivery: null });
    v.order.quantity = 1000;
    v.groups = [first, second];
    await route.fulfill({ response: answer, json: v });
  });
  const accepted = page.getByLabel("Accepted by the buyer"), sheet = page.getByRole("dialog").last();
  await page.goto("/dashboard/?order=1");
  await page.getByLabel("Phone number").fill("9900000002");
  await page.getByLabel("Password").fill("paaludar-demo");
  await button(page, "Sign in").click();
  await button(page, "Record receipt").click();
  await expect(accepted).toHaveValue("290");
  await expect(sheet).not.toContainText("The order has room for");
  others = 720; // the other group's share leaves room for 280
  await page.reload();
  await button(page, "Record receipt").click();
  await expect(accepted).toHaveValue("280");
  await expect(sheet).toContainText("The order has room for 280 from this group.");
});
