import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "@playwright/test";

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "..");
const backendRoot = path.join(repoRoot, "backend");
const workDir = path.join(here, "e2e", ".tmp").replace(/\\/g, "/");

function resolveBrowser(): string | undefined {
  const candidates = [
    process.env.PLAYWRIGHT_BROWSER_PATH,
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
  ].filter((value): value is string => Boolean(value));
  return candidates.find((candidate) => existsSync(candidate));
}

const executablePath = resolveBrowser();

export default defineConfig({
  testDir: "./e2e",
  workers: 1,
  fullyParallel: false,
  timeout: 120_000,
  expect: { timeout: 15_000 },
  use: {
    baseURL: "http://127.0.0.1:5173",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    ...(executablePath ? { launchOptions: { executablePath } } : {}),
  },
  webServer: [
    {
      cwd: backendRoot,
      command: `uv run --locked python scripts/frontend_e2e_server.py serve --port 8765 --work-dir "${workDir}" --model-delay 0.6`,
      url: "http://127.0.0.1:8765/openapi.json",
      timeout: 120_000,
      reuseExistingServer: false,
    },
    {
      cwd: here,
      command: "npm run dev -- --host 127.0.0.1 --port 5173 --strictPort",
      env: {
        ...process.env,
        VITE_API_TARGET: "http://127.0.0.1:8765",
      },
      url: "http://127.0.0.1:5173",
      timeout: 120_000,
      reuseExistingServer: false,
    },
  ],
});
