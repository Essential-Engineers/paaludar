// The end of a first real order, as on the main site: no demo mode, no calls, no payout provider. Members
// read their pay and vote on their leader's phone; the federation pays from its own bank and records it.
import type { APIRequestContext, Browser, Page } from "@playwright/test";
import { expect, test } from "./words";

const G = "SIM-SHG-31", PASSWORD = "paaludar-demo", PIN = "1234";
const button = (page: Page, name: string | RegExp) => page.getByRole("button", { name, exact: typeof name === "string" });
const today = () => new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });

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

test("one group's 100 bags are voted on and paid with no calls and no payout provider", async ({ browser }) => {
  test.setTimeout(90_000);
  const ob = await signIn(browser, "9900000013"), leader = await signIn(browser, "9000000125");
  const due = new Date(Date.now() + 30 * 864e5).toISOString().slice(0, 10);
  const { id } = await ob.call("post", "/orders", { federation_id: "SIM-CLF-03", buyer: "College fest", product: "cloth bag", quantity: 100,
    price_per_piece: 9000, material_per_piece: 3000, due, checked: false });
  const g = `/orders/${id}/groups/${G}`;
  await ob.call("post", `/orders/${id}/quote`, { daily_wage: 40000 });
  await ob.call("post", `/orders/${id}/split`, {});
  await ob.call("post", `/orders/${id}/split/approve`, {});
  await leader.call("post", `${g}/split`, {});
  let sent = 0;
  for (const a of (await ob.call("get", `/orders/${id}`)).assignments) {
    if (!a.proposed) continue;
    await leader.call("post", `/assignments/${a.id}/respond`, { accept: a.proposed });
    await leader.call("post", `/orders/${id}/handovers`, { member_id: a.member, handed_in: a.proposed, passed: a.proposed });
    sent += a.proposed;
  }
  await ob.call("post", `${g}/receipt`, { day: today(), sent, accepted: sent });
  await ob.call("post", `${g}/close`, {});

  // The leader works out the pay and opens the vote; each member votes on her phone with her own PIN.
  const l = leader.page, dialog = l.getByRole("dialog").last();
  await l.goto(`/dashboard/?order=${id}`);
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
  await ob.call("post", `/orders/${id}/buyer-payments`, { amount: report.received, ref: "COLLEGE-UTR-1" });
  const o = ob.page, sheet = o.getByRole("dialog").last();
  await o.goto(`/dashboard/?order=${id}`);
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
  await Promise.all([ob.close(), leader.close()]);
});
