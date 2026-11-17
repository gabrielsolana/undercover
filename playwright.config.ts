import { defineConfig } from "@playwright/test";

// The end-to-end tests run on a backend and a dashboard of their own, on a
// freshly seeded database, so they never touch the queue that `npm run dev` uses.
const backend = "http://127.0.0.1:8001";
const dashboard = "http://localhost:5174";

export default defineConfig({
  testDir: "e2e",
  outputDir: "e2e/test-results",
  reporter: "list",
  use: {
    baseURL: dashboard,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  webServer: [
    {
      command:
        "uv run -m backend.seed && uv run -m uvicorn backend.main:app --port 8001",
      url: `${backend}/api/health`,
      env: { DATABASE_PATH: "e2e/undercover-e2e.db" },
      reuseExistingServer: false,
    },
    {
      command: "npx vite dashboard --port 5174 --strictPort",
      url: dashboard,
      env: { BACKEND_URL: backend },
      reuseExistingServer: false,
    },
  ],
});
