import { vi } from "vitest";

export const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

export interface Call {
  method: string;
  url: string;
  path: string;
  body: Record<string, unknown> | null;
  form: FormData | null;
}

export type Handler = (call: Call) => Response | Promise<Response> | undefined;

/** Stubs global fetch: `handler` answers first, then `/api/auth/me` for the given role, else 404. */
export function stubFetch(role: string, handler: Handler) {
  const calls: Call[] = [];
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();
    const body = typeof init?.body === "string" ? (JSON.parse(init.body) as Record<string, unknown>) : null;
    const form = init?.body instanceof FormData ? init.body : null;
    const call: Call = { method, url, path: url.split("?")[0]!, body, form };
    calls.push(call);
    if (call.path === "/api/auth/me") return json({ email: "t@example.org", role, csrf_token: "csrf" });
    return (await handler(call)) ?? json({ detail: "unhandled" }, 404);
  });
  vi.stubGlobal("fetch", fn);
  return { calls, of: (method: string, re: RegExp) => calls.filter((c) => c.method === method && re.test(c.path)) };
}
