import { devices, test } from "@playwright/test";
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
