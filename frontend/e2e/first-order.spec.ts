// A first real order, as on the main site: no demo mode, no calls, no payout provider. Members
// read their pay and vote on their leader's phone; the federation pays from its own bank and records it.
import type { APIRequestContext, Browser, Page } from "@playwright/test";
import { buyerJourney } from "./buyer-journey";
import { expect, test } from "./words";

const G = "SIM-SHG-31", PASSWORD = "paaludar-demo", PIN = "1234";
const button = (page: Page, name: string | RegExp) => page.getByRole("button", { name, exact: typeof name === "string" });

async function signIn(browser: Browser, phone: string) {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, permissions: ["clipboard-read", "clipboard-write"] });
  const page = await context.newPage();
  await page.goto("/dashboard/");
  await page.getByLabel("Phone number").fill(phone);
  await page.getByLabel("Password").fill(PASSWORD);
  const [login] = await Promise.all([page.waitForResponse("**/auth/login"), button(page, "Sign in").click()]);
  const { csrf } = await login.json() as { csrf: string };
  const call = async <T = any>(method: "get" | "post" | "put", path: string, data?: unknown) => { // eslint-disable-line @typescript-eslint/no-explicit-any
    const r = await (context.request as APIRequestContext)[method](path, { data, headers: { "X-CSRF-Token": csrf } });
    expect(r.ok(), `${path}: ${await r.text()}`).toBeTruthy();
    return await r.json() as T;
  };
  return { page, call, close: () => context.close() };
}

test("a buyer's 100 bags, from the request to the last payment, with no calls and no payout provider", async ({ page: buyer, browser }) => {
  test.setTimeout(150_000);
  await buyerJourney(buyer, browser, { viewport: { width: 390, height: 844 } }, 100); // up to the material counted by the leader
  const ob = await signIn(browser, "9900000013"), leader = await signIn(browser, "9000000125");
  const l = leader.page, o = ob.page, dialog = l.getByRole("dialog").last(), sheet = o.getByRole("dialog").last();
  const id = Math.max(...(await ob.call<{ id: number }[]>("get", "/orders")).map((x) => x.id)), g = `/orders/${id}/groups/${G}`;

  // The leader asks each member in person; no screen promises a call.
  await l.goto(`/dashboard/?order=${id}`);
  await button(l, "Split among members").click();
  await expect(l.getByRole("heading", { name: "Ask each member if her number is right." })).toBeVisible();
  await expect(l.getByRole("main")).not.toContainText(/\bcalls?\b/i);
  const work = ((await ob.call("get", `/orders/${id}`)).assignments as { id: number; member: string; proposed: number }[]).filter((a) => a.proposed);
  for (const a of work) await leader.call("post", `/assignments/${a.id}/respond`, { accept: a.proposed });
  for (const a of work) {
    await leader.call("post", `/orders/${id}/checks`, { member_id: a.member, kind: "first", pieces: 1, faulty: 0, note: null });
    await leader.call("post", `/orders/${id}/handovers`, { member_id: a.member, handed_in: a.proposed, passed: a.proposed });
  }
  await o.goto(`/dashboard/?order=${id}`);
  await button(o, "Record the check").click();
  await sheet.getByRole("button", { name: "Record check" }).click();
  await button(o, "Record receipt").click();
  await sheet.getByRole("button", { name: "Record receipt" }).click();
  await button(o, "Close delivery").click();
  await sheet.getByRole("button", { name: "Close delivery" }).click();
  await expect(button(o, "Close delivery")).toHaveCount(0);

  // The leader works out the pay and opens the vote; each member votes on her phone with her own PIN.
  await l.reload();
  await button(l, "Prepare payout").click();
  await dialog.getByRole("button", { name: "Prepare payout" }).click();
  await button(l, "Start the vote").click();
  await expect(l.getByRole("heading", { name: /more yes votes/ })).toBeVisible();
  const report = await leader.call("get", `${g}/payout`), voters = report.statements as { name: string; share_inr: string }[];
  const need = Math.floor(voters.length / 2) + 1;
  for (const [i, v] of voters.slice(0, need).entries()) {
    await button(l, new RegExp(`^${v.name} `)).click();
    await button(l, "Show her pay, for her PIN and vote").click();
    if (!i) { // a wrong PIN shows nothing
      await dialog.getByLabel(`${v.name}'s PIN (4 digits)`).fill("0000");
      await button(l, "Show her").click();
      await expect(dialog.getByRole("alert")).toBeVisible();
      await expect(dialog).not.toContainText(v.share_inr);
    }
    await dialog.getByLabel(`${v.name}'s PIN (4 digits)`).fill(PIN);
    await button(l, "Show her").click();
    await expect(dialog).toContainText(v.share_inr);
    if (!i) await l.screenshot({ path: "test-results/her-pay.png" });
    await dialog.locator(".hers-answer button").first().click();
    await expect(dialog.getByRole("status")).toBeVisible();
    await dialog.getByRole("button", { name: "Close" }).click();
    await l.getByRole("complementary").getByRole("button", { name: "Close" }).click();
  }
  await expect(l.getByRole("heading", { name: "Your members approved the pay." })).toBeVisible();

  // The federation records the buyer's money, releases, and pays each one itself.
  await ob.call("post", `/orders/${id}/buyer-payments`, { amount: report.received - 100 * 9000 * 0.4, ref: "COLLEGE-UTR-1" }); // after the deposit
  await o.reload();
  await button(o, "Release pay").click();
  await expect(sheet).toContainText("No money moves from this site");
  await expect(sheet).toContainText(voters[0].name); // whose vote was not on a call
  await sheet.getByRole("button", { name: "Release pay" }).click();
  await button(o, "Open the payments").click();
  await expect(sheet.getByRole("listitem")).toHaveCount(voters.length + 1);
  await o.screenshot({ path: "test-results/payments.png" });

  const first = voters[0].name;
  await button(o, `Pay ${first}`).click();
  await button(o, "Copy: Amount").click();
  expect(await o.evaluate(() => navigator.clipboard.readText())).toBe(voters[0].share_inr.replaceAll(",", "").replace(/^(\d+)$/, "$1.00"));
  await o.screenshot({ path: "test-results/pay-one.png" });
  await sheet.getByLabel(/^Bank reference/).fill("612345678901");
  await button(o, "Record as paid").click();
  await expect(sheet.getByRole("listitem")).toHaveCount(voters.length);

  await button(o, `Pay ${voters[1].name}`).click();
  await sheet.getByLabel(/^Bank reference/).fill("612345678901"); // the same reference twice
  await button(o, "Record as paid").click();
  await expect(o.getByRole("alert")).toContainText(`already recorded for ${first}`);
  await sheet.getByLabel("How did you pay?").selectOption("cash");
  await sheet.getByLabel(/^Her PIN/).fill(PIN);
  await button(o, "Record as paid").click();
  await expect(sheet.getByRole("listitem")).toHaveCount(voters.length - 1);

  await button(o, `Pay ${voters[2].name}`).click(); // it could not be paid, so it is tried again
  await button(o, "It could not be paid").click();
  await sheet.getByLabel("Why was it not paid?").fill("UPI ID not found");
  await button(o, "Record as not paid").click();
  await sheet.getByRole("button", { name: "Close" }).click();
  await button(o, "Try again").click();
  await expect(o.getByText(`${voters[2].name} is back in the payments to make`)).toBeVisible();
  await button(o, "Open the payments").click();
  for (let left = voters.length - 1, ref = 700000000001; left > 0; left--, ref++) {
    await sheet.getByRole("listitem").first().getByRole("button").click();
    await sheet.getByLabel(/^Bank reference/).fill(String(ref));
    await button(o, "Record as paid").click();
    if (left > 1) await expect(sheet.getByRole("listitem")).toHaveCount(left - 1);
  }
  await expect(sheet).toContainText("Every payment here has been recorded.");
  const end = await ob.call("get", `${g}/payout`);
  expect(end.status).toBe("paid");
  expect((await ob.call("get", "/ledger/verify")).intact).toBe(true);
  await l.reload();
  await expect(l.getByRole("heading", { name: "Every member has been paid." })).toBeVisible();

  // The buyer's own page: paid, no wrong claims, and every amount whole on a small phone.
  await buyer.setViewportSize({ width: 360, height: 740 });
  await buyer.reload();
  await button(buyer, "Get a tracking link").click();
  await buyer.goto(await buyer.getByLabel("Tracking link").inputValue());
  await expect(buyer.getByText("Balance due now")).toBeVisible();
  await expect(buyer.locator(".big").first()).toHaveText(/^100\s*of 100 pieces accepted by you/);
  await expect(buyer.locator("dd.total")).toHaveText("₹0");
  await expect(buyer.locator("main")).not.toContainText("phone call");
  for (const cell of await buyer.locator("td.n, dl.money dd").all()) expect((await cell.evaluate((e) => {
    const r = document.createRange(); r.selectNodeContents(e); return new Set([...r.getClientRects()].map((x) => Math.round(x.top))).size; }))).toBe(1);
  await buyer.screenshot({ path: "test-results/buyer-paid.png", fullPage: true });
  await Promise.all([ob.close(), leader.close()]);
});
