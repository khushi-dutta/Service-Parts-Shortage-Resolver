import { defineConfig } from "@playwright/test";

const port = process.env.PLAYWRIGHT_PORT || "18001";
const baseURL = process.env.PLAYWRIGHT_BASE_URL || `http://127.0.0.1:${port}`;

export default defineConfig({
  testDir: "./e2e",
  timeout: 30_000,
  retries: process.env.CI ? 1 : 0,
  use: {
    baseURL,
    channel: process.env.PLAYWRIGHT_CHANNEL || undefined,
    trace: "on-first-retry",
  },
  webServer: process.env.PLAYWRIGHT_BASE_URL
    ? undefined
    : {
        command: `python -m uvicorn app.main:app --host 127.0.0.1 --port ${port}`,
        cwd: "../backend",
        env: {
          MANAGER_PIN: process.env.MANAGER_PIN || "e2e-only-manager-pin",
          ADVISOR_PIN: process.env.ADVISOR_PIN || "e2e-only-advisor-pin",
          AUTH_SECRET_KEY: "",
          DATABASE_URL: "sqlite:///e2e-resolver.db",
          CHECKPOINT_DB_PATH: "e2e-graph.db",
          RATE_LIMIT_AUTH_PER_MIN: "30",
          ARC_API_BASE_URL: "",
          GEMINI_API_KEY: "",
          OPENAI_API_KEY: "",
          ANTHROPIC_API_KEY: "",
        },
        url: `${baseURL}/api/health`,
        reuseExistingServer: false,
        timeout: 60_000,
      },
});
