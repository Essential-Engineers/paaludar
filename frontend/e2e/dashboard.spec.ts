import type { Page } from "@playwright/test";
import { expect, test } from "./words";

const phones = {
  admin: "9900000001",
  office: "9900000002",
  viewer: "9900000003",
  leader: "9000000001",
};

function button(page: Page, name: string | RegExp) {
  return page.getByRole("button", { name, exact: typeof name === "string" });
}

async function signIn(page: Page, role: keyof typeof phones) {
  // Pin the seeded order even if another test has created a newer one.
  await page.goto("/dashboard/?order=1");
  await page.getByLabel("Phone number").fill(phones[role]);
  await page.getByLabel("Password").fill("paaludar-demo");
  await button(page, "Sign in").click();
  await expect(page.getByText(/Cloth bag for Simulated Corporate Buyer/)).toBeVisible();
}

test("landing page leads to sign-in and signing out ends the admin session", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: "Sign in", exact: true }).click();
  await page.getByLabel("Phone number").fill(phones.admin);
  await page.getByLabel("Password").fill("incorrect");
  await button(page, "Sign in").click();
  await expect(page.getByRole("alert")).toContainText(/wrong phone number or password/i);

  await page.getByLabel("Password").fill("paaludar-demo");
  await button(page, "Sign in").click();
  await button(page, "Accounts").click();
  await expect(page.getByText("Auditor, Mandya CLF")).toBeVisible();
  await button(page, "Sign out").click();
  await expect(button(page, "Sign in")).toBeVisible();
  await page.reload();
  await expect(button(page, "Sign in")).toBeVisible();
});

test("a viewer can inspect the timeline but cannot manage orders or payments", async ({ page }) => {
  await signIn(page, "viewer");
  const timeline = page.getByRole("region", { name: "What happened today" });
  await expect(timeline.getByRole("listitem")).toHaveCount(5);
  await button(page, /^Show all/).click();
  await expect(timeline).toContainText("The federation approved the split across groups");
  await expect(page.getByRole("list", { name: "Where the order is" }).getByRole("listitem").filter({ hasText: "Making" })).toHaveAttribute("aria-current", "step");
  await button(page, /^Sri Lakshmi SHG .* made/).click();
  await expect(page.getByRole("complementary", { name: "Sri Lakshmi SHG" })).toBeVisible();
  await button(page, "Close").click();
  await expect(button(page, /^Buyer's payments/)).toBeDisabled();
  await expect(button(page, /^Buyer's tracking link/)).toHaveCount(0);
  await expect(button(page, "New order")).toHaveCount(0);
  await expect(button(page, "Accounts")).toHaveCount(0);
});

test("a leader records a member's count on mobile and sees only her group's activity", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await signIn(page, "leader");
  const timeline = page.getByRole("region", { name: "What happened today" });
  await expect(timeline).toContainText("Sri Lakshmi SHG");
  await expect(timeline).not.toContainText("Durga Mahila SHG");
  await button(page, /^Savitha /).click();
  await button(page, /^Enter her count/).click();
  await page.getByLabel("Pieces", { exact: true }).fill("12");
  await button(page, "Save count").click();
  await expect(timeline).toContainText("12 pieces made");
  await page.reload();
  await expect(button(page, /^Savitha .*Made 12 of/)).toBeVisible();
});

test("a leader reports an absence without disclosing the reason in the federation timeline", async ({ page }) => {
  await signIn(page, "leader");
  await button(page, /^Geetha /).click();
  await button(page, "Record an absence").click();
  await page.getByLabel("Days").fill("2");
  await page.getByLabel("Reason").selectOption("family event");
  await button(page, "Record absence").click();
  await expect(button(page, /^Geetha .*Away/)).toBeVisible();
  await button(page, "Close").click();

  await button(page, "Sign out").click();
  await expect(button(page, "Sign in")).toBeVisible();
  await signIn(page, "office");
  const timeline = page.getByRole("region", { name: "What happened today" });
  await expect(timeline).toContainText(/Geetha will be away from .* for 2 days/);
  await expect(timeline).not.toContainText("family event");
});

test("an office bearer records a payment, shares its receipt and revokes buyer access", async ({ page, browser }) => {
  await signIn(page, "office");
  await button(page, /^Buyer's payments/).click();
  await page.getByLabel("Amount (₹)").fill("1250");
  await page.getByLabel("Bank reference").fill("E2E-1250");
  await button(page, "Record payment").click();
  await expect(button(page, /^Buyer's payments/)).toContainText("₹1,250");
  const timeline = page.getByRole("region", { name: "What happened today" });
  await expect(timeline).toContainText("payment of ₹1,250");
  await expect(timeline).not.toContainText("E2E-1250");

  await button(page, /^Buyer's tracking link/).click();
  await button(page, "Create a link").click();
  const url = await page.getByLabel(/^Send this link/).inputValue();
  const buyer = await browser.newPage();
  try {
    await buyer.goto(url);
    await expect(buyer.getByRole("heading", { name: "Cloth bag" })).toBeVisible();
    await expect(buyer.getByRole("row", { name: /E2E-1250/ })).toContainText("₹1,250");
    await expect(buyer.getByRole("main")).not.toContainText("Sri Lakshmi SHG");
    await button(page, "Switch off").click();
    await expect(page.getByText("Switched off", { exact: true })).toBeVisible();
    await buyer.reload();
    await expect(buyer.getByRole("heading", { name: "Link not active" })).toBeVisible();
    await expect(buyer.getByText("E2E-1250")).toHaveCount(0);
  } finally {
    await buyer.close();
  }
});

test("an office bearer creates, costs and approves an order with a ten percent reserve", async ({ page }) => {
  await signIn(page, "office");
  await button(page, "New order").click();
  await button(page, "Fill in by hand").click();
  await page.getByLabel("Buyer", { exact: true }).fill("Market Cooperative");
  await page.getByLabel("Product", { exact: true }).fill("cloth bag");
  await page.getByLabel("Who can make it").selectOption({ label: "Tailoring and stitched goods" });
  await page.getByLabel("Pieces", { exact: true }).fill("1000");
  await page.getByLabel("Price a piece").fill("60");
  await page.getByLabel("Material a piece").fill("18");
  await page.getByLabel("Other costs").fill("2000");
  const due = new Date(Date.now() + 28 * 86400000);
  await page.getByLabel("Due date").fill(due.toISOString().slice(0, 10));
  await button(page, "Save order").click();
  await expect(page.getByText(/Cloth bag for Market Cooperative/)).toBeVisible();
  await button(page, "Work out the cost").click();
  await button(page, "Split across groups").click();
  const split = page.getByRole("region", { name: "Proposed split" });
  await expect(split).toContainText("Kept back in reserve: 100 pieces");
  await button(page, "Approve split").click();
  await expect(page.getByRole("region", { name: "What happened today" })).toContainText("The federation approved the split");
  await expect(page.getByRole("region", { name: "Where each group stands" })).toContainText("900 pieces are with groups");
});
