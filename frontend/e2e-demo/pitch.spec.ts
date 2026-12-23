import { expect, test, type Page } from "@playwright/test";
import { buyerJourney } from "../e2e/buyer-journey";

const button = (page: Page, name: string | RegExp) => page.getByRole("button", { name, exact: typeof name === "string" });
const today = (page: Page) => page.getByRole("region", { name: "What happened today" });

async function enterAs(page: Page, name: RegExp) {
  await page.goto("/dashboard/?order=1");
  await page.getByRole("region", { name: "Demo accounts" }).getByRole("button", { name }).click();
  await expect(page.getByText(/Cloth bag for Simulated Corporate Buyer/)).toBeVisible();
}

const outside: string[] = [];
test.beforeEach(async ({ page, baseURL }) => {
  // The venue may have no internet beyond this site: web fonts are cut off, and nothing else may be asked for.
  outside.length = 0;
  await page.route(/^https:\/\/fonts\.(googleapis|gstatic)\.com\//, (r) => r.abort());
  page.on("request", (r) => {
    const { protocol, origin, hostname } = new URL(r.url());
    if (/^(https?|wss?):$/.test(protocol) && origin !== new URL(baseURL!).origin && !hostname.startsWith("fonts.")) outside.push(r.url());
  });
});
test.afterEach(() => expect(outside).toEqual([]));

for (const who of [/^Office bearer, Mandya/, /leader, Sri Lakshmi/, /leader, Durga Mahila/]) {
  test(`today's news is on the home page of ${who.source}`, async ({ page }) => {
    await enterAs(page, who);
    await expect(today(page).getByRole("listitem").first()).toBeVisible();
    await expect(today(page)).toContainText(/pieces made|voted on the pay/);
  });
}

test("a pasted order is read, costed, split and approved without an AI service", async ({ page }) => {
  await enterAs(page, /^Office bearer, Mandya/);
  await button(page, "New order").click();
  await button(page, "Use the sample order").click();
  await button(page, "Read the order").click();
  await expect(page.getByText("Every value was found in the order.")).toBeVisible();
  await expect(page.getByText(/Simulated reading/)).toBeVisible();
  await expect(page.getByLabel("Pieces", { exact: true })).toHaveValue("2000");
  await button(page, "Save order").click();
  await expect(page.getByText(/Cloth bag for Simulated Cooperative Stores/)).toBeVisible();
  await button(page, "Work out the cost").click();
  await button(page, "Split across groups").click();
  await button(page, "Approve split").click();
  await expect(today(page)).toContainText("The federation approved the split");
});

test("a member's vote on screen decides the pay, and the buyer follows the order", async ({ page, browser }) => {
  await enterAs(page, /leader, Durga Mahila/);
  await button(page, /^Leela /).click();
  await button(page, /^Play her vote call/).click();
  const phone = page.getByRole("dialog", { name: /^Leela: Her statement and vote/ });
  await phone.getByRole("button", { name: "Ring her phone (on screen)" }).click();
  await expect(phone.getByRole("listitem")).toHaveCount(1);
  await phone.getByLabel("What she says or presses").fill("1234");
  await phone.getByRole("button", { name: "Send" }).click();
  await expect(phone.getByRole("listitem")).toHaveCount(3);
  await phone.getByRole("button", { name: "1", exact: true }).click();
  await phone.getByRole("button", { name: "Close" }).click();
  await page.goto("/dashboard/?order=1");
  await expect(today(page)).toContainText(/6 approved/);

  await page.getByRole("combobox", { name: "Signed in as" }).selectOption({ label: "Office bearer, Mandya CLF" });
  await button(page, /^Buyer's tracking link/).click();
  await button(page, "Create a link").click();
  const url = await page.getByLabel(/^Send this link/).inputValue();
  const buyer = await (await browser.newContext()).newPage();
  await buyer.goto(url);
  await expect(buyer.getByRole("heading", { name: "Cloth bag" })).toBeVisible();
  await expect(buyer.getByRole("main")).not.toContainText("Durga Mahila SHG");
  await buyer.context().close();
});

test("a buyer's request becomes an order the leader understands before any work", async ({ page, browser }, info) => {
  test.setTimeout(90_000);
  const { baseURL, httpCredentials, ignoreHTTPSErrors, viewport } = info.project.use;
  await buyerJourney(page, browser, { baseURL, httpCredentials, ignoreHTTPSErrors, viewport, timezoneId: "Asia/Kolkata" });
});
