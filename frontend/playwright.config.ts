import { defineConfig } from "@playwright/test";

declare const process: { env: Record<string, string | undefined> }; // no Node types in this project
const port = Number(process.env.E2E_PORT ?? 18766); // set it to run two parts side by side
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
