import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { LoginForm } from "@/components/LoginForm";
import { MfaEnroll } from "@/components/MfaEnroll";
import { setCsrfToken } from "@/lib/api";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: push }) }));

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}
function renderForm() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <LoginForm />
    </QueryClientProvider>,
  );
}

describe("LoginForm", () => {
  const fetchMock = vi.fn();
  beforeEach(() => {
    fetchMock.mockReset();
    push.mockReset();
    setCsrfToken(null);
    vi.stubGlobal("fetch", fetchMock);
  });
  afterEach(() => vi.unstubAllGlobals());

  it("login form shows MFA step after password", async () => {
    fetchMock.mockResolvedValueOnce(json(200, { mfa_required: true, enrollment_required: false, csrf_token: "c1" }));
    renderForm();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("이메일"), "admin@example.org");
    await user.type(screen.getByLabelText("비밀번호"), "correct horse battery");
    await user.click(screen.getByRole("button", { name: "로그인" }));

    const code = await screen.findByLabelText("인증 코드 (6자리)");
    expect(code).toHaveAttribute("inputmode", "numeric");
    expect(code).toHaveAttribute("maxlength", "6");
    expect(screen.queryByLabelText("비밀번호")).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0]![0]).toBe("/api/auth/login");
  });

  it("verifies the code with the CSRF token from the login step and goes to /admin", async () => {
    fetchMock
      .mockResolvedValueOnce(json(200, { mfa_required: true, enrollment_required: false, csrf_token: "c1" }))
      .mockResolvedValueOnce(json(200, { csrf_token: "c2", role: "ADMIN" }));
    renderForm();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("이메일"), "admin@example.org");
    await user.type(screen.getByLabelText("비밀번호"), "pw");
    await user.click(screen.getByRole("button", { name: "로그인" }));
    await user.type(await screen.findByLabelText("인증 코드 (6자리)"), "123456");
    await user.click(screen.getByRole("button", { name: "확인" }));

    await waitFor(() => expect(push).toHaveBeenCalledWith("/admin"));
    const [url, init] = fetchMock.mock.calls[1]!;
    expect(url).toBe("/api/auth/mfa/verify");
    expect(new Headers(init.headers).get("X-CSRF-Token")).toBe("c1");
    expect(JSON.parse(init.body)).toEqual({ code: "123456" });
  });

  it("shows a generic message on bad credentials and a rate-limit message on 429", async () => {
    fetchMock
      .mockResolvedValueOnce(json(401, { detail: "invalid credentials" }))
      .mockResolvedValueOnce(json(429, { detail: "too many attempts, try again later" }));
    renderForm();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("이메일"), "a@example.org");
    await user.type(screen.getByLabelText("비밀번호"), "pw");
    await user.click(screen.getByRole("button", { name: "로그인" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("이메일 또는 비밀번호");
    expect(alert).not.toHaveTextContent(/존재하지/);

    await user.click(screen.getByRole("button", { name: "로그인" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("잠시 후"));
  });

  it("first login with enrollment_required fetches the enrollment secret", async () => {
    fetchMock
      .mockResolvedValueOnce(json(200, { mfa_required: true, enrollment_required: true, csrf_token: "c1" }))
      .mockResolvedValueOnce(json(200, { secret: "JBSWY3DPEHPK3PXP", otpauth_uri: "otpauth://totp/x?secret=JBSWY3DPEHPK3PXP" }));
    renderForm();
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("이메일"), "a@example.org");
    await user.type(screen.getByLabelText("비밀번호"), "pw");
    await user.click(screen.getByRole("button", { name: "로그인" }));
    expect(await screen.findByText("JBSWY3DPEHPK3PXP")).toBeInTheDocument();
    expect(fetchMock.mock.calls[1]![0]).toBe("/api/auth/mfa/enroll");
  });
});

describe("MfaEnroll", () => {
  it("QR/enroll view renders secret and URI", () => {
    const uri = "otpauth://totp/Consent:a%40example.org?secret=JBSWY3DPEHPK3PXP&issuer=Consent";
    const { container } = render(<MfaEnroll secret="JBSWY3DPEHPK3PXP" otpauthUri={uri} />);
    expect(screen.getByText("JBSWY3DPEHPK3PXP")).toBeInTheDocument();
    expect(container.querySelector("svg")).not.toBeNull(); // QR code
    expect(screen.getByRole("img", { name: /QR/ })).toBeInTheDocument();
    // the URI is available as text for password managers that cannot scan
    expect(screen.getByText(uri)).toBeInTheDocument();
  });
});
