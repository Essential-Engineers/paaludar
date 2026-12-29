// A buyer's request, from the public form to a leader's split. Used by CI and by the pitch rehearsal.
// It uses the Tumakuru federation, so the Mandya order the other tests and the pitch open stays the newest there.
import { expect, type Browser, type Page } from "@playwright/test";

const button = (page: Page, name: string | RegExp) => page.getByRole("button", { name, exact: typeof name === "string" });

async function signIn(page: Page, phone: string) {
  await page.goto("/dashboard/");
  await page.getByLabel("Phone number").fill(phone);
  await page.getByLabel("Password").fill("paaludar-demo");
  await button(page, "Sign in").click();
}

/** On a phone the navigation is behind a menu. */
async function go(page: Page, name: string) {
  const menu = button(page, "Menu");
  await expect(button(page, name).or(menu).first()).toBeVisible();
  if (await menu.isVisible()) await menu.click();
  await button(page, name).click();
}

const due = () => new Date(Date.now() + 60 * 864e5).toISOString().slice(0, 10);

export async function buyerJourney(buyer: Page, browser: Browser, context: Parameters<Browser["newContext"]>[0], pieces = 300) {
  buyer.on("dialog", (d) => d.accept());
  const office = await (await browser.newContext(context)).newPage(), leader = await (await browser.newContext(context)).newPage();
  const product = "Conference bag", request = new RegExp(`${pieces} ${product}`), deposit = (pieces * 90 * 0.4).toLocaleString("en-IN");

  // The buyer asks, without an account.
  await buyer.goto("/");
  await buyer.getByRole("link", { name: "Request an order" }).last().click();
  await buyer.getByLabel("Product").fill(product);
  await buyer.getByLabel("Kind of work").selectOption("tailoring");
  await buyer.getByLabel("How many pieces or packs").fill(String(pieces));
  await buyer.getByLabel("Needed by").fill(due());
  await buyer.getByLabel("Size", { exact: true }).fill("14 x 16 inch");
  await buyer.getByLabel("State").selectOption("Karnataka");
  await buyer.getByLabel("District").fill("Tumakuru");
  await buyer.getByLabel("Where should it be delivered?").fill("Town hall, Tumakuru");
  const fed = buyer.getByRole("radio", { name: /Tumakuru Cluster Level Federation/ });
  await expect(fed).toBeChecked();
  await button(buyer, "Send request").click();
  await expect(buyer.getByRole("alert")).toContainText("Your name");
  await buyer.getByLabel("Your name").fill("Simulated buyer D");
  await buyer.getByLabel("Mobile number").fill("99000 00104");
  await buyer.getByLabel("What kind of buyer are you?").selectOption("company");
  await buyer.getByRole("checkbox").check();
  await buyer.waitForTimeout(3000); // a form sent within three seconds is taken for a bot's
  await button(buyer, "Send request").click();
  await expect(buyer.getByRole("heading", { name: "Request sent. Keep this page." })).toBeVisible();

  // The federation checks, phones and sends terms.
  await signIn(office, "9900000013");
  await button(office, "See requests").click();
  await button(office, request).click();
  await expect(office.getByRole("heading", { name: "Your groups can make this in time" })).toBeVisible();
  await button(office, "Phone the buyer").click();
  await office.getByLabel("What you agreed on the call").fill("Confirmed by phone.");
  await button(office, "Record the call").click();
  await button(office, "Write the terms").click();
  await office.getByLabel("Price each to the buyer (₹)").fill("90");
  await office.getByLabel("Material for each (₹)").fill("30");
  await expect(office.getByText(/The price leaves/)).toBeVisible();
  await office.getByLabel("It must have, one on each line").fill("Double-stitched handles");
  await button(office, "Send terms").click();
  await expect(office.getByRole("heading", { name: "The buyer is reading your terms" })).toBeVisible();

  // The buyer agrees; the deposit makes it an order.
  await buyer.reload();
  await expect(buyer.getByText("Double-stitched handles")).toBeVisible();
  await button(buyer, "I agree to these terms").click();
  await expect(buyer.getByRole("heading", { name: new RegExp(`Pay the deposit to confirm: ₹${deposit}`) })).toBeVisible();
  await office.reload();
  await button(office, "See requests").click();
  await button(office, request).click();
  await button(office, "Record the deposit").click();
  await office.getByLabel("Bank reference").fill("SIMULATED-UTR-2");
  await button(office, "Confirm the order").click();
  await button(office, "Open the order").click();

  // Split, then a sample the buyer approves.
  await button(office, "Split across groups").click();
  await button(office, "Approve split").click();
  await button(office, "Send a sample").click();
  await office.getByLabel("Photo of the sample").setInputFiles("../scripts/demo_sample.jpg");
  await button(office, "Send sample").click();
  await expect(office.getByRole("heading", { name: "The buyer is checking the sample" })).toBeVisible();
  await buyer.reload();
  await button(buyer, "Approve this sample").click();
  await expect(buyer.getByRole("heading", { name: "You approved the sample" })).toBeVisible();
  await office.reload();
  await button(office, "Copy sent").click();
  await expect(office.getByText("sample on its way")).toBeVisible();

  // The federation buys the cloth, now that the sample is approved, and sends the group its part.
  await button(office, "Add a material").first().click();
  await office.getByRole("textbox", { name: "Material", exact: true }).fill("Cotton canvas");
  await office.getByRole("spinbutton", { name: "For one piece" }).fill("0.6");
  await office.getByRole("dialog").getByRole("button", { name: "Add material" }).click();
  await button(office, "Record a purchase").first().click();
  await office.getByLabel("Paid in all (₹)").fill("9000");
  await office.getByLabel("From", { exact: true }).fill("Simulated Textile Mill");
  await office.getByRole("dialog").getByRole("button", { name: "Record purchase" }).click();
  await button(office, "Record what you send").first().click();
  await button(office, "Record as sent").click();
  await expect(office.getByText(/on the way/)).toBeVisible();

  // The leader confirms she has understood before she can split the work.
  await signIn(leader, "9000000125");
  await expect(leader.getByText("Double-stitched handles")).toBeVisible();
  await expect(button(leader, "Split among members")).toHaveCount(0);
  await button(leader, "Our sample has arrived").click();
  await button(leader, "We have understood").click();
  await expect(leader.getByRole("heading", { name: "Your group's material is on its way." })).toBeVisible();
  await button(leader, "It has arrived").first().click();
  await button(leader, "Record count").click();
  await expect(button(leader, "Split among members")).toBeVisible();

  // The admin sees who buyers can find.
  await button(office, "Sign out").click();
  await signIn(office, "9900000001");
  await go(office, "Federations");
  await expect(office.getByText("The buyers' form is open")).toBeVisible();
  await Promise.all([office.context().close(), leader.context().close()]);
}
