import type { FullConfig } from "@playwright/test";

/**
 * The throwaway SUPER_ADMIN (known password + TOTP secret, in the separate
 * `<db>_e2e` database) is created by the `backend-e2e` service on start-up
 * (frontend/e2e/seed_e2e.py), because only that container can reach the
 * database. This setup waits until the whole chain answers
 * (browser -> Next :3000 -> /api rewrite -> backend-e2e -> db) and warms up the
 * Next dev compiler so the first test does not time out on cold routes.
 */
export default async function globalSetup(config: FullConfig) {
  const base = config.projects[0]?.use.baseURL ?? process.env.E2E_BASE_URL ?? "http://localhost:3000";
  for (const v of ["E2E_EMAIL", "E2E_PASSWORD", "E2E_TOTP_SECRET"]) {
    if (!process.env[v]) throw new Error(`${v} is not set; run via 'docker compose --profile e2e run --rm e2e'`);
  }

  const deadline = Date.now() + 120_000;
  let lastError = "";
  while (Date.now() < deadline) {
    try {
      const res = await fetch(`${base}/api/health/db`);
      if (res.ok) break;
      lastError = `status ${res.status}`;
    } catch (e) {
      lastError = String(e);
    }
    await new Promise((r) => setTimeout(r, 2000));
    if (Date.now() >= deadline) throw new Error(`stack not ready: ${lastError}`);
  }

  for (const path of ["/admin/login", "/admin"]) {
    await fetch(`${base}${path}`).catch(() => undefined); // compile routes ahead of the tests
  }
}
