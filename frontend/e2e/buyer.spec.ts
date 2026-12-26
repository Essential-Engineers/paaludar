import { devices } from "@playwright/test";
import { test } from "./words";
import { shortDate } from "../src/format";
import { buyerJourney } from "./buyer-journey";

test("a buyer's request becomes an order the leader understands before any work", async ({ page, browser, baseURL }) => {
  test.setTimeout(60_000);
  await buyerJourney(page, browser, { baseURL, timezoneId: "Asia/Kolkata" });
});
test.describe("on a phone", () => {
  test.use({ viewport: devices["Pixel 7"].viewport });
  for (const path of ["/", "/request"]) test(`${path} fits the screen`, async ({ page }) => {
    await page.goto(path);
    await page.getByRole("heading", { level: 1 }).waitFor();
    test.expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  });
});

test("a time just after midnight in India is shown as that day, not the day before", async ({ page }) => {
  const moment = "2026-12-24T19:09:00+00:00"; // 00:39 on the 25th in India
  test.expect([shortDate(moment), shortDate("2026-12-24")]).toEqual(["25 December", "24 December"]);
  await page.goto("/request");
  const shown = (d: string) => page.evaluate(`longDate(${JSON.stringify(d)})`);
  test.expect([await shown(moment), await shown("2026-12-24")]).toEqual(["25 December 2026", "24 December 2026"]);
});
