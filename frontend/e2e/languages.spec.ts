import { expect, test } from "@playwright/test";

const kannada = { today: "ಇಂದು", accounts: "ಖಾತೆಗಳು", signIn: "ಸೈನ್ ಇನ್" };

test("a chosen language holds from the landing page through the dashboard, and back to English", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Language", { exact: true }).selectOption({ label: "ಕನ್ನಡ" });
  await expect(page.locator("html")).toHaveAttribute("lang", "kn");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("ಒಂದು ಆರ್ಡರ್. ಹಲವು ಕೈಗಳು.");
  await expect(page.getByText("आज कितने बने?")).toBeVisible(); // the sample of each call stays in its own language

  await page.goto("/dashboard/?order=1");
  await page.locator("input[name=phone]").fill("9900000002");
  await page.locator("input[name=password]").fill("paaludar-demo");
  await page.getByRole("button", { name: kannada.signIn, exact: true }).click();
  await expect(page.getByRole("button", { name: kannada.today, exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Simulated Corporate Buyer"); // names stay as written
  await page.reload();
  await page.getByRole("button", { name: kannada.accounts, exact: true }).click();
  await expect(page.getByText("ಪದಾಧಿಕಾರಿ, Mandya CLF").first()).toBeVisible();

  await page.locator("select.lang").selectOption("en");
  await expect(page.getByRole("button", { name: "Today", exact: true })).toBeVisible();
});

test("a link can open in a language, and an unknown one changes nothing", async ({ page }) => {
  await page.goto("/request?lang=ta");
  await expect(page.locator("html")).toHaveAttribute("lang", "ta");
  await expect(page.locator("select[name=trade]")).toBeVisible();
  await expect(page.locator("main")).not.toContainText("Kind of work");
  await page.goto("/?lang=xx");
  await expect(page.locator("html")).toHaveAttribute("lang", "ta"); // the last choice still holds
});
