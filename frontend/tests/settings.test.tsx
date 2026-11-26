import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsView } from "@/components/admin/SettingsView";
import { setCsrfToken } from "@/lib/api";
import { generatePassword, isHttpUrl, isRatio } from "@/lib/settings";
import { json, stubFetch } from "./admin-mock";
import { renderWithClient } from "./render";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), message: vi.fn() }, Toaster: () => null }));
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }));

beforeEach(() => {
  setCsrfToken(null);
  vi.mocked(toast.success).mockClear();
  vi.mocked(toast.error).mockClear();
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const PROVISIONAL = { version: 0, approved: false, provisional: true, target_ratio: null, target_op: "GTE", joint_rep_threshold: { num: 3, den: 4 }, area_requirement_applies: false };
const draft = (over: Record<string, unknown> = {}) => ({
  id: "p1", version: 1, approved: false, approved_by_email: null, approved_at: null, target_ratio: "1/2", target_op: "GT",
  joint_rep_threshold: "3/4", area_requirement_applies: false, created_at: "2026-11-26T00:00:00Z",
  law_refs: [{ law: "사용자입력법", article: "제1조", note: null, url: "https://example.org/law" }], ...over,
});

function policyApi(items: unknown[] = [], active: unknown = PROVISIONAL) {
  return (c: { path: string; method: string }) => {
    if (c.path === "/api/admin/policies" && c.method === "GET") return json({ active, items });
    if (c.path === "/api/super/users" && c.method === "GET") return json({ items: [], total: 0 });
    return undefined;
  };
}

describe("settings access", () => {
  it.each(["ADMIN", "DATA_ENTRY", "READ_ONLY"])("%s sees a 403 notice and nothing is fetched", async (role) => {
    const api = stubFetch(role, policyApi());
    renderWithClient(<SettingsView />);
    expect(await screen.findByText("이 화면은 최고관리자만 사용할 수 있습니다.")).toBeInTheDocument();
    expect(api.of("GET", /policies|super\/users/)).toHaveLength(0);
    expect(screen.queryByRole("tab")).toBeNull();
  });
});

describe("policies", () => {
  it("form has no prefilled ratio, no default op and no default threshold", async () => {
    const user = userEvent.setup();
    stubFetch("SUPER_ADMIN", policyApi());
    renderWithClient(<SettingsView />);
    await user.click(await screen.findByRole("button", { name: "새 정책 버전 작성" }));
    const form = await screen.findByRole("form", { name: "새 정책 버전" });
    for (const label of ["목표 동의율 분자", "목표 동의율 분모", "공동소유 대표 동의 기준 분자", "공동소유 대표 동의 기준 분모"]) {
      expect(within(form).getByLabelText(label)).toHaveValue("");
      expect(within(form).getByLabelText(label)).not.toHaveAttribute("placeholder");
    }
    expect(within(form).getByText(/목표 동의율은 법령·행정기관 확인 후 분수/)).toBeInTheDocument();
    expect(within(form).getByRole("radio", { name: "이상" })).not.toBeChecked();
    expect(within(form).getByRole("radio", { name: "초과" })).not.toBeChecked();
    expect(within(form).getByRole("checkbox", { name: /면적 요건/ })).not.toBeChecked();
    expect(form.textContent).not.toMatch(/\b(50|60|66|75)(\.\d+)?\s*%/);
  });

  it("validates op, threshold and law ref URL; saves a NEW unapproved version with exact fractions", async () => {
    const user = userEvent.setup();
    const api = stubFetch("SUPER_ADMIN", (c) => {
      if (c.path === "/api/admin/policies" && c.method === "PUT") return json(draft({ version: 2 }), 201);
      return policyApi()(c);
    });
    renderWithClient(<SettingsView />);
    await user.click(await screen.findByRole("button", { name: "새 정책 버전 작성" }));
    const form = await screen.findByRole("form", { name: "새 정책 버전" });
    await user.type(within(form).getByLabelText("목표 동의율 분자"), "2");
    await user.type(within(form).getByLabelText("목표 동의율 분모"), "3");
    expect(within(form).getByText("= 66.67%")).toBeInTheDocument(); // live echo, display only
    await user.type(within(form).getByLabelText("법령명 1"), "사용자입력법");
    await user.type(within(form).getByLabelText("출처 URL 1"), "javascript:alert(1)");
    await user.click(within(form).getByRole("button", { name: "초안으로 저장" }));
    expect(await within(form).findByText("목표 판정 방식(이상/초과)을 선택하세요.")).toBeInTheDocument();
    expect(within(form).getByText("공동소유 대표 동의 기준의 분자와 분모를 입력하세요.")).toBeInTheDocument();
    expect(within(form).getByText("http:// 또는 https:// 로 시작하는 주소만 입력할 수 있습니다.")).toBeInTheDocument();
    expect(api.of("PUT", /policies$/)).toHaveLength(0);

    await user.click(within(form).getByRole("radio", { name: "초과" }));
    await user.type(within(form).getByLabelText("공동소유 대표 동의 기준 분자"), "5");
    await user.type(within(form).getByLabelText("공동소유 대표 동의 기준 분모"), "4");
    await user.clear(within(form).getByLabelText("출처 URL 1"));
    await user.type(within(form).getByLabelText("출처 URL 1"), "https://example.org/x");
    await user.click(within(form).getByRole("button", { name: "초안으로 저장" }));
    expect(await within(form).findByText(/분자 ≤ 분모/)).toBeInTheDocument();
    expect(api.of("PUT", /policies$/)).toHaveLength(0);
    await user.clear(within(form).getByLabelText("공동소유 대표 동의 기준 분자"));
    await user.type(within(form).getByLabelText("공동소유 대표 동의 기준 분자"), "3");
    await user.click(within(form).getByRole("button", { name: "초안으로 저장" }));
    await waitFor(() => expect(api.of("PUT", /policies$/)).toHaveLength(1));
    expect(api.of("PUT", /policies$/)[0]!.body).toEqual({
      target_ratio: "2/3", target_op: "GT", joint_rep_threshold: "3/4", area_requirement_applies: false, approved: false,
      law_refs: [{ law: "사용자입력법", article: null, note: null, url: "https://example.org/x" }],
    });
  });

  it("an empty ratio is saved as null (draft only); a half-filled one is refused", async () => {
    const user = userEvent.setup();
    const api = stubFetch("SUPER_ADMIN", (c) => (c.method === "PUT" ? json(draft({ target_ratio: null }), 201) : policyApi()(c)));
    renderWithClient(<SettingsView />);
    await user.click(await screen.findByRole("button", { name: "새 정책 버전 작성" }));
    const form = await screen.findByRole("form", { name: "새 정책 버전" });
    await user.click(within(form).getByRole("radio", { name: "이상" }));
    await user.type(within(form).getByLabelText("공동소유 대표 동의 기준 분자"), "1");
    await user.type(within(form).getByLabelText("공동소유 대표 동의 기준 분모"), "1");
    await user.type(within(form).getByLabelText("법령명 1"), "x");
    await user.type(within(form).getByLabelText("목표 동의율 분자"), "2");
    await user.click(within(form).getByRole("button", { name: "초안으로 저장" }));
    expect(await within(form).findByText(/목표 동의율: 분자와 분모를/)).toBeInTheDocument();
    expect(api.of("PUT", /policies$/)).toHaveLength(0);
    await user.clear(within(form).getByLabelText("목표 동의율 분자"));
    await user.click(within(form).getByRole("button", { name: "초안으로 저장" }));
    await waitFor(() => expect(api.of("PUT", /policies$/)).toHaveLength(1));
    expect(api.of("PUT", /policies$/)[0]!.body!.target_ratio).toBeNull();
    expect(api.of("PUT", /policies$/)[0]!.body!.joint_rep_threshold).toBe("1/1");
  });

  it("shows the provisional default panel when nothing is approved", async () => {
    stubFetch("SUPER_ADMIN", policyApi([draft()]));
    renderWithClient(<SettingsView />);
    expect(await screen.findByText("기본(잠정) 정책 — 승인된 정책 없음")).toBeInTheDocument();
    expect(screen.getByText(/승인된 정책이 없으면 공식 동의율은 '잠정'으로만 표시됩니다/)).toBeInTheDocument();
    expect(screen.getByText("참고: 도시 및 주거환경정비법 제21조·시행령 제33조 (검토·확인 필요)")).toBeInTheDocument();
    const link = screen.getByRole("link", { name: /사용자입력법/ });
    expect(link).toHaveAttribute("rel", expect.stringContaining("noopener"));
    expect(link).toHaveAttribute("href", "https://example.org/law");
  });

  it("approve asks for confirmation with the consequences, then posts", async () => {
    const user = userEvent.setup();
    const api = stubFetch("SUPER_ADMIN", (c) => {
      if (c.path === "/api/admin/policies/1/approve") return json(draft({ approved: true }));
      return policyApi([draft()])(c);
    });
    renderWithClient(<SettingsView />);
    await user.click(await screen.findByRole("button", { name: "버전 1 승인" }));
    const dlg = await screen.findByRole("alertdialog");
    expect(dlg).toHaveTextContent(
      "승인하면 이후 산정 결과의 공식(잠정) 동의율이 이 정책 기준으로 계산됩니다. 법령·행정기관 확인이 끝난 정책만 승인하세요.",
    );
    expect(api.of("POST", /approve/)).toHaveLength(0);
    await user.click(within(dlg).getByRole("button", { name: "승인 확인" }));
    await waitFor(() => expect(api.of("POST", /policies\/1\/approve$/)).toHaveLength(1));
  });

  it("a draft without target ratio cannot be approved", async () => {
    stubFetch("SUPER_ADMIN", policyApi([draft({ target_ratio: null })]));
    renderWithClient(<SettingsView />);
    expect(await screen.findByRole("button", { name: "버전 1 승인" })).toBeDisabled();
    expect(screen.getByText("목표 동의율이 없어 승인할 수 없습니다.")).toBeInTheDocument();
  });

  it("highlights the effective approved policy", async () => {
    const active = { ...PROVISIONAL, version: 2, approved: true, provisional: false, target_ratio: { num: 1, den: 2 }, target_op: "GT" };
    stubFetch("SUPER_ADMIN", policyApi([draft({ version: 2, approved: true, approved_by_email: "boss@example.org", approved_at: "2026-11-26T01:00:00Z" }), draft()], active));
    renderWithClient(<SettingsView />);
    const row = (await screen.findByText("현재 적용")).closest("tr")!;
    expect(row).toHaveTextContent("boss@example.org");
    expect(screen.queryByText("기본(잠정) 정책 — 승인된 정책 없음")).toBeNull();
  });
});

describe("helpers", () => {
  it("validators and generator", () => {
    expect(isRatio("0.5") && isRatio("1") && isRatio(".75")).toBe(true);
    expect(isRatio("0") || isRatio("1.5") || isRatio("50") || isRatio("")).toBe(false);
    expect(isHttpUrl("https://x.org") && isHttpUrl("http://x.org/a")).toBe(true);
    expect(isHttpUrl("javascript:alert(1)") || isHttpUrl("ftp://x.org") || isHttpUrl("x.org")).toBe(false);
    const spy = vi.spyOn(crypto, "getRandomValues");
    const a = generatePassword();
    expect(a.length).toBeGreaterThanOrEqual(20);
    expect(spy).toHaveBeenCalled();
    expect(generatePassword()).not.toBe(a);
  });
});

describe("users", () => {
  const me = { id: "me", email: "t@example.org", role: "SUPER_ADMIN", active: true, mfa_enrolled: true, created_at: "2026-11-01T00:00:00Z" };
  const other = { id: "u2", email: "kim@example.org", role: "DATA_ENTRY", active: true, mfa_enrolled: true, created_at: "2026-11-02T00:00:00Z" };

  function usersApi(extra?: (c: { path: string; method: string; body: Record<string, unknown> | null }) => Response | undefined) {
    return (c: { path: string; method: string; body: Record<string, unknown> | null }) => {
      const x = extra?.(c);
      if (x) return x;
      if (c.path === "/api/super/users" && c.method === "GET") return json({ items: [me, other], total: 2 });
      if (c.path === "/api/admin/policies") return json({ active: PROVISIONAL, items: [] });
      return undefined;
    };
  }

  async function openUsers(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByRole("tab", { name: "사용자 관리" }));
    return screen.findByRole("table", { name: "사용자 목록" });
  }

  it("generated password is shown once, never stored, logged, cached or toasted, and cleared on close", async () => {
    const user = userEvent.setup();
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    const logs = [vi.spyOn(console, "log"), vi.spyOn(console, "info"), vi.spyOn(console, "warn"), vi.spyOn(console, "error"), vi.spyOn(console, "debug")];
    const api = stubFetch("SUPER_ADMIN", usersApi((c) => (c.path === "/api/super/users" && c.method === "POST" ? json({ id: "n1", email: "new@example.org", role: "READ_ONLY" }, 201) : undefined)));
    const { client } = renderWithClient(<SettingsView />);
    await openUsers(user);
    await user.click(screen.getByRole("button", { name: "사용자 추가" }));
    let dlg = await screen.findByRole("dialog", { name: "사용자 추가" });
    const role = within(dlg).getByLabelText("역할");
    expect(role).toHaveValue(""); // no default role
    await user.type(within(dlg).getByLabelText("이메일"), "new@example.org");
    await user.selectOptions(role, "READ_ONLY");
    await user.click(within(dlg).getByRole("button", { name: "무작위 생성" }));
    const shown = within(dlg).getByTestId("generated-password").textContent!;
    expect(shown.length).toBeGreaterThanOrEqual(20);
    expect(within(dlg).getByText(/다시 볼 수 없습니다/)).toBeInTheDocument();
    expect(within(dlg).getByRole("button", { name: "비밀번호 복사" })).toBeInTheDocument();
    await user.click(within(dlg).getByRole("button", { name: "사용자 만들기" }));
    await waitFor(() => expect(api.of("POST", /super\/users$/)).toHaveLength(1));
    expect(api.of("POST", /super\/users$/)[0]!.body).toEqual({ email: "new@example.org", role: "READ_ONLY", password: shown });
    expect(await within(dlg).findByText(/사용자를 만들었습니다/)).toBeInTheDocument();
    expect(within(dlg).getByTestId("generated-password")).toHaveTextContent(shown); // still visible until closed

    const everywhere = JSON.stringify([
      client.getQueryCache().getAll().map((q) => [q.queryKey, q.state.data]),
      client.getMutationCache().getAll().map((m) => m.state),
      vi.mocked(toast.success).mock.calls, vi.mocked(toast.error).mock.calls,
      setItem.mock.calls, logs.map((l) => l.mock.calls), window.location.href,
    ]);
    expect(everywhere).not.toContain(shown);

    await user.click(within(dlg).getByRole("button", { name: "닫기" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(document.body.textContent).not.toContain(shown);
    await user.click(screen.getByRole("button", { name: "사용자 추가" }));
    dlg = await screen.findByRole("dialog", { name: "사용자 추가" });
    expect(within(dlg).queryByTestId("generated-password")).toBeNull();
    expect(within(dlg).getByLabelText("이메일")).toHaveValue("");
  });

  it("manual password must be at least 12 characters", async () => {
    const user = userEvent.setup();
    const api = stubFetch("SUPER_ADMIN", usersApi());
    renderWithClient(<SettingsView />);
    await openUsers(user);
    await user.click(screen.getByRole("button", { name: "사용자 추가" }));
    const dlg = await screen.findByRole("dialog", { name: "사용자 추가" });
    await user.type(within(dlg).getByLabelText("이메일"), "x@example.org");
    await user.selectOptions(within(dlg).getByLabelText("역할"), "ADMIN");
    await user.click(within(dlg).getByRole("radio", { name: "직접 입력" }));
    const pw = within(dlg).getByLabelText("초기 비밀번호");
    expect(pw).toHaveAttribute("type", "password");
    expect(pw).toHaveAttribute("autocomplete", "new-password");
    await user.type(pw, "short-pw");
    await user.click(within(dlg).getByRole("button", { name: "사용자 만들기" }));
    expect(await within(dlg).findByText("비밀번호는 12자 이상이어야 합니다.")).toBeInTheDocument();
    expect(api.of("POST", /super\/users$/)).toHaveLength(0);
  });

  it("maps self / last-super-admin errors to Korean", async () => {
    const user = userEvent.setup();
    stubFetch("SUPER_ADMIN", usersApi((c) => (c.method === "PATCH" ? json({ detail: "last super admin" }, 409) : undefined)));
    renderWithClient(<SettingsView />);
    const table = await openUsers(user);
    const row = within(table).getByText("kim@example.org").closest("tr")!;
    await user.selectOptions(within(row).getByLabelText("kim@example.org 역할"), "READ_ONLY");
    await user.click(within(row).getByRole("button", { name: "kim@example.org 역할 변경" }));
    expect(await screen.findByText("활성 최고관리자가 최소 1명은 있어야 합니다. 다른 최고관리자를 먼저 지정하세요.")).toBeInTheDocument();
  });

  it("own row: no deactivate / demote / reset controls", async () => {
    const user = userEvent.setup();
    stubFetch("SUPER_ADMIN", usersApi());
    renderWithClient(<SettingsView />);
    const table = await openUsers(user);
    const mine = within(table).getByText("t@example.org").closest("tr")!;
    expect(within(mine).getByText("본인 계정")).toBeInTheDocument();
    expect(within(mine).queryByRole("button", { name: /비활성화|MFA 재설정|비밀번호 재설정|역할 변경/ })).toBeNull();
  });

  it("deactivate and MFA reset are confirmed with the session consequences", async () => {
    const user = userEvent.setup();
    const api = stubFetch("SUPER_ADMIN", usersApi((c) => {
      if (c.method === "PATCH") return json({ ...other, active: false });
      if (c.path.endsWith("/reset-mfa")) return json({ id: "u2", mfa_enrolled: false, sessions_revoked: true });
      return undefined;
    }));
    renderWithClient(<SettingsView />);
    const table = await openUsers(user);
    const row = within(table).getByText("kim@example.org").closest("tr")!;
    await user.click(within(row).getByRole("button", { name: "kim@example.org 비활성화" }));
    let dlg = await screen.findByRole("alertdialog");
    expect(dlg).toHaveTextContent("모든 로그인 세션이 즉시 종료");
    await user.click(within(dlg).getByRole("button", { name: "비활성화 확인" }));
    await waitFor(() => expect(api.of("PATCH", /users\/u2$/)).toHaveLength(1));
    expect(api.of("PATCH", /users\/u2$/)[0]!.body).toEqual({ active: false });

    await user.click(within(row).getByRole("button", { name: "kim@example.org MFA 재설정" }));
    dlg = await screen.findByRole("alertdialog");
    expect(dlg).toHaveTextContent("다음 로그인 때 2단계 인증을 다시 등록");
    expect(dlg).toHaveTextContent("모든 로그인 세션이 즉시 종료");
    await user.click(within(dlg).getByRole("button", { name: "MFA 재설정 확인" }));
    await waitFor(() => expect(api.of("POST", /users\/u2\/reset-mfa$/)).toHaveLength(1));
  });

  it("password reset sends the new password once and never echoes it in a toast", async () => {
    const user = userEvent.setup();
    const api = stubFetch("SUPER_ADMIN", usersApi((c) => (c.path.endsWith("/reset-password") ? json({ id: "u2", sessions_revoked: true }) : undefined)));
    renderWithClient(<SettingsView />);
    const table = await openUsers(user);
    const row = within(table).getByText("kim@example.org").closest("tr")!;
    await user.click(within(row).getByRole("button", { name: "kim@example.org 비밀번호 재설정" }));
    const dlg = await screen.findByRole("dialog", { name: "비밀번호 재설정" });
    expect(dlg).toHaveTextContent("모든 로그인 세션이 즉시 종료");
    await user.click(within(dlg).getByRole("button", { name: "무작위 생성" }));
    const shown = within(dlg).getByTestId("generated-password").textContent!;
    await user.click(within(dlg).getByRole("button", { name: "비밀번호 재설정 확인" }));
    await waitFor(() => expect(api.of("POST", /reset-password$/)).toHaveLength(1));
    expect(api.of("POST", /reset-password$/)[0]!.body).toEqual({ password: shown });
    expect(JSON.stringify(vi.mocked(toast.success).mock.calls)).not.toContain(shown);
  });
});
