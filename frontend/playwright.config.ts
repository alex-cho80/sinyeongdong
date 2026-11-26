import { defineConfig } from "@playwright/test";

// Runs inside the compose `e2e` profile (see README); the browser reaches the
// Next server as http://localhost:3000 so the Secure session cookie is stored.
export default defineConfig({
  testDir: "./e2e",
  globalSetup: "./e2e/global-setup.ts",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1, // the backend login rate limit is per email+ip; keep runs serial
  retries: 0,
  reporter: [["list"]],
  outputDir: "/tmp/pw-results",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    locale: "ko-KR",
    trace: "off",
    // software WebGL (SwiftShader) so the MapLibre map renders in a GPU-less container
    launchOptions: { args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] },
  },
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
});
