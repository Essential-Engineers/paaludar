// When things don't go to plan: a member can't finish, and an order is cancelled and paid back.
import type { Page } from "@playwright/test";
import { expect, test } from "./words";

const button = (page: Page, name: string | RegExp) => page.getByRole("button", { name, exact: typeof name === "string" });
const dialog = (page: Page) => page.getByRole("dialog").last();

async function signIn(page: Page, phone: string, path = "/dashboard/") {
  await page.goto(path);
  await page.getByLabel("Phone number").fill(phone);
  await page.getByLabel("Password").fill("paaludar-demo");
  await button(page, "Sign in").click();
}

test("a leader gives a member's pieces to another, who agrees in person", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await signIn(page, "9000000001", "/dashboard/?order=1");
  await button(page, /^Savitha /).click();
  await button(page, "Give her pieces to others").click();
  const inputs = dialog(page).getByLabel(/^Pieces to ask /);
  await expect(inputs.first()).toBeVisible();
  for (const x of await inputs.all()) await x.fill("0");
  await dialog(page).getByLabel("Pieces to ask Kavya for").fill("5");
  await button(page, "Go ahead").click();
  const panel = page.getByRole("complementary", { name: "Savitha" });
  await expect(panel).toContainText("5 to Kavya, no answer yet");
  await button(page, "Close").click();
  await button(page, /^Kavya /).click();
  await expect(page.getByRole("complementary", { name: "Kavya" })).toContainText("taken over from Savitha");
  await button(page, /^Record her answer to the extra work/).click();
  await dialog(page).getByLabel("Her answer").selectOption("yes");
  await dialog(page).getByRole("button", { name: "Record answer" }).click();
  await expect(page.getByRole("complementary", { name: "Kavya" })).not.toContainText("taken over from Savitha");
});

test("the federation cancels an order before work starts and records the refund", async ({ page }) => {
  await signIn(page, "9900000002");
  await button(page, "See requests").click();
  await button(page, /Kitchen apron/).click();
  await button(page, "Record the deposit").click();
  await page.getByLabel("Bank reference").fill("SIMULATED-UTR-9");
  await button(page, "Confirm the order").click();
  await button(page, "Open the order").click();
  await button(page, /^Cancel the order/).click();
  await dialog(page).getByLabel("Who is ending it?").selectOption("federation");
  await dialog(page).getByLabel("Reason").fill("The groups are full");
  await dialog(page).getByRole("button", { name: "Cancel the order" }).click();
  await expect(page.getByText("Cancelled by the federation on")).toBeVisible();
  await button(page, "Record the refund").click();
  await dialog(page).getByLabel("Bank reference").fill("SIMULATED-REFUND-1");
  await dialog(page).getByRole("button", { name: "Record refund" }).click();
  await expect(page.getByRole("heading", { name: "This order is over." })).toBeVisible();
});

test("a member who wants to stop is off the list, and a wrong name is put right", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await signIn(page, "9000000125");
  await expect(button(page, "My group").or(button(page, "Menu")).first()).toBeVisible();
  if (!await button(page, "My group").isVisible()) await button(page, "Menu").click();
  await button(page, "My group").click();
  await page.getByRole("button", { name: "Correct Hamsa's details" }).click();
  await page.getByLabel("Name", { exact: true }).fill("Hamsaveni");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await page.getByRole("button", { name: "Hamsaveni wants to stop" }).click();
  await page.getByRole("checkbox").check();
  await page.screenshot({ path: "test-results/stop.png" });
  await page.getByRole("button", { name: "Stop and remove her details" }).click();
  await expect(page.getByRole("button", { name: "Hamsaveni wants to stop" })).toHaveCount(0);
  await expect(page.getByText("Hamsaveni")).toHaveCount(0);
  await page.screenshot({ path: "test-results/group.png", fullPage: true });
});
