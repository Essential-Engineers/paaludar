import { defineConfig } from "@playwright/test";

const port = 18766;
const baseURL = `http://127.0.0.1:${port}`;

export default defineConfig({
  testDir: "./e2e",
  forbidOnly: true,
  workers: 1,
  use: { baseURL, timezoneId: "Asia/Kolkata", trace: "retain-on-failure" },
  webServer: {
    cwd: "..",
    command: `bash frontend/e2e/server.sh ${port}`,
    url: baseURL + "/healthz",
    gracefulShutdown: { signal: "SIGTERM", timeout: 10_000 },
    timeout: 120_000,
  },
});
