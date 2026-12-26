import { defineConfig } from "@playwright/test";
import { resolve } from "node:path";

const previewURL = process.env.DELLIVERY_E2E_BASE_URL;
const baseURL = previewURL || "http://127.0.0.1:3100";
const fixtureOrigin = "http://127.0.0.1:3101";

export default defineConfig({
  testDir: "./e2e",
  testIgnore: previewURL ? "**/synthetic-stack.spec.ts" : undefined,
  use: {
    baseURL,
    channel: process.env.PLAYWRIGHT_CHANNEL || undefined,
  },
  webServer: previewURL ? undefined : [
    {
      command: "uv run --frozen python -m tests.e2e_stack",
      cwd: resolve(__dirname, "../.."),
      url: `${fixtureOrigin}/health`,
    },
    {
      command: "npm run dev -- --hostname 127.0.0.1 --port 3100",
      env: { API_ORIGIN: fixtureOrigin },
      url: baseURL,
      timeout: 45000,
    },
  ],
});
