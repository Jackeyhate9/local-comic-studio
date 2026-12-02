import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests/public_browser",
  workers: 1,
  timeout: 30000,
  use: {
    baseURL: "http://127.0.0.1:3000",
    browserName: "chromium",
    channel: "msedge",
    headless: true,
  },
  reporter: [["list"]],
});
