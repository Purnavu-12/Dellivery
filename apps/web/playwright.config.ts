import { defineConfig } from "@playwright/test";

const previewURL = process.env.DELLIVERY_E2E_BASE_URL;
const baseURL = previewURL || "http://127.0.0.1:3100";

export default defineConfig({
  testDir: "./e2e",
  use: {
    baseURL,
    channel: process.env.PLAYWRIGHT_CHANNEL || undefined,
  },
  webServer: previewURL ? undefined : {
    command: "npm run dev -- --hostname 127.0.0.1 --port 3100",
    url: baseURL,
    reuseExistingServer: !process.env.CI,
    timeout: 45000,
  },
});
