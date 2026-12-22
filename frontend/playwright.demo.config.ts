// The pitch, rehearsed against a running demo (docs/environments.md). Reset the demo before each run:
// the vote can be decided once. DEMO_URL, GATE_USER and GATE_PASSWORD come from the environment;
// DEMO_ADDRESS (host:port) tests a server before its DNS name exists.
import { defineConfig, devices } from "@playwright/test";

const { DEMO_URL, GATE_USER = "", GATE_PASSWORD = "", DEMO_ADDRESS } = process.env;
if (!DEMO_URL) throw new Error("set DEMO_URL, for example https://demo.paaludar.online");

export default defineConfig({
  testDir: "./e2e-demo",
  forbidOnly: true,
  workers: 1,
  timeout: 45_000,
  use: {
    baseURL: DEMO_URL, timezoneId: "Asia/Kolkata", trace: "retain-on-failure",
    httpCredentials: { username: GATE_USER, password: GATE_PASSWORD, origin: DEMO_URL },
    ignoreHTTPSErrors: !!DEMO_ADDRESS,
    launchOptions: DEMO_ADDRESS ? { args: [`--host-resolver-rules=MAP ${new URL(DEMO_URL).host} ${DEMO_ADDRESS}`] } : {},
  },
  projects: [
    { name: "desktop", use: { viewport: { width: 1366, height: 768 } } },
    { name: "mobile", use: { ...devices["Pixel 7"] } },
  ],
});
