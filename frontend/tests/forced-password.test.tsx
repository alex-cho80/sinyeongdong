import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AdminLayout from "@/app/admin/layout";
import { setCsrfToken } from "@/lib/api";
import { _resetSessionState } from "@/lib/session";

const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: replace, replace }), usePathname: () => "/admin" }));
vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), message: vi.fn() }, Toaster: () => null }));
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }));

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

beforeEach(() => {
  setCsrfToken(null);
  _resetSessionState();
  replace.mockReset();
});
afterEach(() => vi.unstubAllGlobals());

describe("I9: forced password change right after MFA", () => {
  it("a session with must_change_password sees only the change-password screen until it succeeds", async () => {
    let mustChange = true;
    const calls: { url: string; method: string; body: unknown }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      calls.push({ url, method, body: init?.body ? JSON.parse(String(init.body)) : null });
      if (url === "/api/auth/me") return json(200, { email: "new@x.org", role: "ADMIN", csrf_token: "t", must_change_password: mustChange });
      if (url === "/api/auth/change-password") {
        mustChange = false;
        return json(200, { ok: true });
      }
      return json(200, {});
    }));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <AdminLayout>
          <p>관리 화면 본문</p>
        </AdminLayout>
      </QueryClientProvider>,
    );
    expect(await screen.findByRole("heading", { name: "비밀번호를 먼저 변경하세요" })).toBeInTheDocument();
    expect(screen.queryByText("관리 화면 본문")).toBeNull();
    expect(screen.queryByRole("navigation")).toBeNull();

    const user = userEvent.setup();
    await user.type(screen.getByLabelText("현재 비밀번호"), "initial-password-1");
    await user.type(screen.getByLabelText(/새 비밀번호 \(/), "my-own-password-42");
    await user.type(screen.getByLabelText("새 비밀번호 확인"), "my-own-password-42");
    await user.click(screen.getByRole("button", { name: "변경" }));
    expect(await screen.findByText("관리 화면 본문")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("heading", { name: "비밀번호를 먼저 변경하세요" })).toBeNull());
    expect(calls.filter((c) => c.url === "/api/auth/change-password")).toHaveLength(1);
  });
});
