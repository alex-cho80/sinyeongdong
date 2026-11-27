import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsView } from "@/components/admin/SettingsView";
import { TargetRateSummary } from "@/components/admin/TargetRateSummary";
import { setCsrfToken } from "@/lib/api";
import { TARGET_APPROVE_CONSEQUENCE, percentEcho, percentOf, percentToFraction, ruleExample, targetText } from "@/lib/targetRate";
import { json, stubFetch, type Call } from "./admin-mock";
import { renderWithClient } from "./render";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), message: vi.fn() }, Toaster: () => null }));
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }));

const REASON = "변경 사유 (필수, 500자 이하)";
beforeEach(() => setCsrfToken(null));
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

// Values below are TEST inputs typed by the tests; the product never suggests or seeds a target.
const PROVISIONAL = { version: 0, approved: false, provisional: true, target_ratio: null, target_op: "GTE", joint_rep_threshold: { num: 1, den: 2 }, area_requirement_applies: false };
const row = (over: Record<string, unknown> = {}) => ({
  id: "p", version: 1, approved: true, approved_by_email: "super@example.org", approved_at: "2026-11-20T01:00:00Z",
  target_ratio: "2/3", target_op: "GTE", joint_rep_threshold: "1/2", area_requirement_applies: false, created_at: "2026-11-20T00:00:00Z",
  law_refs: [{ law: "시험용 법령", article: "제1조", note: null, url: "https://example.org/law" }],
  created_by_email: "super@example.org", change_reason: "처음 설정", based_on_version: null, ...over,
});
const activeOf = (r: ReturnType<typeof row>) => ({ version: r.version, approved: true, provisional: false, target_ratio: { num: 2, den: 3 }, target_op: r.target_op, joint_rep_threshold: { num: 1, den: 2 }, area_requirement_applies: false });

function api(items: unknown[], active: unknown, extra?: (c: Call) => Response | undefined) {
  return (c: Call) => {
    const r = extra?.(c);
    if (r) return r;
    if (c.path === "/api/admin/policies" && c.method === "GET") return json({ active, items });
    if (c.path === "/api/super/users") return json({ items: [], total: 0 });
    return undefined;
  };
}

async function fillAll(user: ReturnType<typeof userEvent.setup>, dlg: HTMLElement) {
  await user.type(within(dlg).getByLabelText("목표 동의율 분자"), "3");
  await user.type(within(dlg).getByLabelText("목표 동의율 분모"), "4");
  await user.click(within(dlg).getByRole("radio", { name: /^이상/ }));
  await user.type(within(dlg).getByLabelText("공유 대표 기준 분자"), "1");
  await user.type(within(dlg).getByLabelText("공유 대표 기준 분모"), "2");
  await user.click(within(dlg).getByRole("radio", { name: "적용하지 않음" }));
  await user.click(within(dlg).getByRole("radio", { name: /^토지 공유자는 1인으로/ }));
  await user.type(within(dlg).getByLabelText("법령명 1"), "시험용 법령");
  await user.type(within(dlg).getByLabelText(REASON), "최초 설정");
}

describe("target-rate helpers", () => {
  it("percent echo is exact where it can be, approximate otherwise", () => {
    expect(percentEcho("3", "4")).toBe("= 75%");
    expect(percentEcho("1", "8")).toBe("= 12.5%");
    expect(percentEcho("2", "3")).toBe("≈ 66.67%");
    expect(percentEcho("", "4")).toBeNull();
    expect(percentEcho("5", "4")).toBeNull();
    expect(percentOf({ num: 1, den: 1 }).text).toBe("100%");
    expect(targetText({ num: 3, den: 4 }, "GTE")).toBe("75% 이상 (3/4)");
    expect(targetText({ num: 2, den: 3 }, "GT")).toBe("약 66.67% 초과 (2/3)");
  });

  it("% shortcut accepts only whole percentages (exact fractions)", () => {
    expect(percentToFraction("75")).toEqual({ num: 3, den: 4 });
    expect(percentToFraction("50%")).toEqual({ num: 1, den: 2 });
    expect(percentToFraction("100")).toEqual({ num: 1, den: 1 });
    for (const bad of ["33.3", "66.67", "0", "101", "", "abc", "-5"]) expect(percentToFraction(bad)).toHaveProperty("error");
  });

  it("plain-Korean examples follow 이상 / 초과", () => {
    expect(ruleExample({ num: 3, den: 4 }, "GTE").text).toMatch(/^80명 중 60명이면 달성, 59명이면 미달/);
    expect(ruleExample({ num: 3, den: 4 }, "GT").text).toMatch(/^80명 중 61명이면 달성, 60명이면 미달/);
    expect(ruleExample({ num: 1, den: 1 }, "GT").impossible).toBe(true);
  });
});

describe("목표 동의율 card + dialog (settings)", () => {
  it("empty state, nothing prefilled, live echo, % shortcut and its exact-fraction rule", async () => {
    const user = userEvent.setup();
    stubFetch("SUPER_ADMIN", api([], PROVISIONAL));
    renderWithClient(<SettingsView />);
    const card = await screen.findByTestId("target-card");
    expect(within(card).getByText("목표 동의율이 아직 설정되지 않았습니다")).toBeInTheDocument();
    await user.click(within(card).getByRole("button", { name: "설정하기" }));
    const dlg = await screen.findByRole("dialog", { name: "목표 동의율 설정" });
    for (const l of ["목표 동의율 분자", "목표 동의율 분모", "공유 대표 기준 분자", "공유 대표 기준 분모", "법령명 1"]) {
      expect(within(dlg).getByLabelText(l)).toHaveValue("");
    }
    for (const r of within(dlg).getAllByRole("radio")) expect(r).not.toBeChecked();
    expect(within(dlg).getByLabelText(REASON)).toHaveValue("");
    expect(within(dlg).getByLabelText("시작 값")).toHaveValue("");
    expect(dlg.textContent).not.toMatch(/\b(50|60|66|75)(\.\d+)?\s*%/); // no suggested target anywhere

    await user.type(within(dlg).getByLabelText("목표 동의율 분자"), "2");
    await user.type(within(dlg).getByLabelText("목표 동의율 분모"), "3");
    expect(within(dlg).getByText("≈ 66.67%")).toBeInTheDocument();

    const pct = within(dlg).getByLabelText(/퍼센트로 입력/);
    await user.type(pct, "33.3");
    await user.click(within(dlg).getByRole("button", { name: "분수로 바꾸기" }));
    expect(within(dlg).getByText(/퍼센트는 1~100 사이의 정수/)).toBeInTheDocument();
    expect(within(dlg).getByLabelText("목표 동의율 분자")).toHaveValue("2"); // unchanged
    await user.clear(pct);
    await user.type(pct, "75");
    await user.click(within(dlg).getByRole("button", { name: "분수로 바꾸기" }));
    expect(within(dlg).getByLabelText("목표 동의율 분자")).toHaveValue("3");
    expect(within(dlg).getByLabelText("목표 동의율 분모")).toHaveValue("4");
    expect(within(dlg).getByText("= 75%")).toBeInTheDocument();

    await user.click(within(dlg).getByRole("radio", { name: /^이상/ }));
    expect(within(dlg).getByTestId("rule-example")).toHaveTextContent("80명 중 60명이면 달성");
    await user.click(within(dlg).getByRole("radio", { name: /^초과/ }));
    expect(within(dlg).getByTestId("rule-example")).toHaveTextContent("80명 중 61명이면 달성, 60명이면 미달");
  });

  it("validation: nothing is sent until every field and the reason are given", async () => {
    const user = userEvent.setup();
    const calls = stubFetch("SUPER_ADMIN", api([], PROVISIONAL));
    renderWithClient(<SettingsView />);
    await user.click(await screen.findByRole("button", { name: "설정하기" }));
    const dlg = await screen.findByRole("dialog", { name: "목표 동의율 설정" });
    await user.click(within(dlg).getByRole("button", { name: "초안 저장" }));
    expect(within(dlg).getByText("목표 동의율의 분자와 분모를 입력하세요.")).toBeInTheDocument();
    expect(within(dlg).getByText("판정 방식(이상/초과)을 선택하세요.")).toBeInTheDocument();
    expect(within(dlg).getByText("면적 요건을 적용하는지 선택하세요.")).toBeInTheDocument();
    expect(within(dlg).getByText("법령 근거를 하나 이상 입력하세요.")).toBeInTheDocument();
    expect(within(dlg).getByText("변경 사유를 입력하세요.")).toBeInTheDocument();
    expect(within(dlg).getByText("토지 공유자 산정 방식을 선택하세요.")).toBeInTheDocument();
    expect(calls.of("PUT", /policies/)).toHaveLength(0);
  });

  it("(0012) 토지 동의율 section: empty by default, own 이상/초과, co-owner switch, sent with the policy", async () => {
    const user = userEvent.setup();
    const calls = stubFetch("SUPER_ADMIN", api([], PROVISIONAL, (c) => (c.method === "PUT" ? json(row({ target_ratio: "3/4", land_target_ratio: "3/10", land_target_op: "GTE", land_count_each_coowner: true }), 201) : undefined)));
    renderWithClient(<SettingsView />);
    await user.click(await screen.findByRole("button", { name: "설정하기" }));
    const dlg = await screen.findByRole("dialog", { name: "목표 동의율 설정" });
    expect(within(dlg).getByRole("heading", { name: /토지 동의율 \(토지 소유자 수 기준\)/ })).toBeInTheDocument();
    expect(within(dlg).getByLabelText("토지 목표 동의율 분자")).toHaveValue("");
    expect(within(dlg).getByLabelText("토지 목표 동의율 분모")).toHaveValue("");
    expect(dlg.textContent).not.toMatch(/30\s*%/); // the land target is never suggested
    await fillAll(user, dlg);
    // a land fraction without its operator is refused
    await user.type(within(dlg).getByLabelText("토지 목표 동의율 분자"), "3");
    await user.type(within(dlg).getByLabelText("토지 목표 동의율 분모"), "10");
    expect(within(dlg).getByText("= 30%")).toBeInTheDocument();
    await user.click(within(dlg).getByRole("button", { name: "초안 저장" }));
    expect(within(dlg).getByText("토지 동의율의 판정 방식(이상/초과)을 선택하세요.")).toBeInTheDocument();
    expect(calls.of("PUT", /policies/)).toHaveLength(0);
    await user.click(within(dlg).getByRole("radio", { name: "토지 동의율 이상" }));
    await user.click(within(dlg).getByRole("radio", { name: /^토지 공유자를 각각 1인으로/ }));
    await user.click(within(dlg).getByRole("button", { name: "저장 후 승인" }));
    const confirm = await screen.findByRole("alertdialog");
    expect(confirm).toHaveTextContent("새 토지 동의율 목표: 30% 이상 (3/10)");
    await user.click(within(confirm).getByRole("button", { name: "승인 확인" }));
    const [put] = calls.of("PUT", /policies/);
    expect(put!.body).toMatchObject({ target_ratio: "3/4", land_target_ratio: "3/10", land_target_op: "GTE", land_count_each_coowner: true, approved: true });
  });

  it("(0012) edit diff shows the land target and the co-owner rule", async () => {
    const user = userEvent.setup();
    const v1 = row({ land_target_ratio: "3/10", land_target_op: "GTE", land_count_each_coowner: false });
    stubFetch("SUPER_ADMIN", api([v1], activeOf(v1)));
    renderWithClient(<SettingsView />);
    const card = await screen.findByTestId("target-card");
    expect(within(card).getByTestId("land-target-value")).toHaveTextContent("30% 이상 (3/10)");
    await user.click(within(card).getByRole("button", { name: "목표 동의율 수정" }));
    const dlg = await screen.findByRole("dialog", { name: "목표 동의율 수정" });
    expect(within(dlg).getByLabelText("토지 목표 동의율 분자")).toHaveValue("3");
    const diff = within(dlg).getByTestId("target-diff");
    expect(diff).toHaveTextContent("바뀐 항목 없음");
    await user.click(within(dlg).getByRole("radio", { name: /^토지 공유자를 각각 1인으로/ }));
    expect(within(diff).getByRole("row", { name: /토지 공유자 산정/ })).toHaveAttribute("data-changed", "true");
    await user.clear(within(dlg).getByLabelText("토지 목표 동의율 분자"));
    await user.clear(within(dlg).getByLabelText("토지 목표 동의율 분모"));
    await user.click(within(dlg).getByRole("button", { name: "판정 방식 지우기" }));
    expect(within(diff).getByRole("row", { name: /토지 동의율 목표/ })).toHaveTextContent("미설정");
  });

  it("(0013) 토지 동의율 대상 필지: unticked by default, worded, sent, confirmed and shown in the diff", async () => {
    const user = userEvent.setup();
    const calls = stubFetch("SUPER_ADMIN", api([], PROVISIONAL, (c) => (c.method === "PUT" ? json(row({ target_ratio: "3/4", land_include_building_lots: true }), 201) : undefined)));
    renderWithClient(<SettingsView />);
    await user.click(await screen.findByRole("button", { name: "설정하기" }));
    const dlg = await screen.findByRole("dialog", { name: "목표 동의율 설정" });
    const box = within(dlg).getByRole("checkbox", { name: "건물이 서 있는 필지의 토지 소유자도 토지 동의율에 포함 (법적 해석 확인 후 선택)" });
    expect(box).not.toBeChecked();
    expect(within(dlg).getByTestId("land-lots-help")).toHaveTextContent("토지 동의율은 건물이 없는 토지(‘토지만 있는 필지’)의 소유자 동의율입니다");
    await fillAll(user, dlg);
    await user.click(box);
    expect(within(dlg).getByTestId("land-lots-help")).toHaveTextContent("건물이 서 있는 필지의 토지 소유자(호 소유자의 대지권");
    await user.click(within(dlg).getByRole("button", { name: "저장 후 승인" }));
    const confirm = await screen.findByRole("alertdialog");
    expect(confirm).toHaveTextContent("토지 동의율 대상 필지: 건물이 서 있는 필지의 토지 소유자 포함");
    await user.click(within(confirm).getByRole("button", { name: "승인 확인" }));
    const [put] = calls.of("PUT", /policies/);
    expect(put!.body).toMatchObject({ land_include_building_lots: true, approved: true });
  });

  it("(0014) 동의율 산정 대상: the PUBLIC-owner checkbox is off by default, worded, confirmed, sent and diffed", async () => {
    const user = userEvent.setup();
    const calls = stubFetch("SUPER_ADMIN", api([], PROVISIONAL, (c) => (c.method === "PUT" ? json(row({ target_ratio: "3/4", exclude_public_owners: true }), 201) : undefined)));
    renderWithClient(<SettingsView />);
    await user.click(await screen.findByRole("button", { name: "설정하기" }));
    const dlg = await screen.findByRole("dialog", { name: "목표 동의율 설정" });
    expect(within(dlg).getByRole("heading", { name: /동의율 산정 대상/ })).toBeInTheDocument();
    const box = within(dlg).getByRole("checkbox", { name: "국·공유지 소유자(재산관리청, 종류가 공공인 소유자)를 동의율 산정에서 제외 — 시행령 제33조는 재산관리청을 각각 1인으로 산정하므로 구청 확인 필요" });
    expect(box).not.toBeChecked();
    expect(within(dlg).getByTestId("public-owners-help")).toHaveTextContent("기본: 재산관리청은 기관마다 1인으로");
    await fillAll(user, dlg);
    await user.click(box);
    expect(within(dlg).getByTestId("public-owners-help")).toHaveTextContent("분모와 분자 모두에서 빠집니다");
    await user.click(within(dlg).getByRole("button", { name: "저장 후 승인" }));
    const confirm = await screen.findByRole("alertdialog");
    expect(confirm).toHaveTextContent("국·공유지 소유자: 국·공유지 소유자 제외");
    await user.click(within(confirm).getByRole("button", { name: "승인 확인" }));
    const [put] = calls.of("PUT", /policies/);
    expect(put!.body).toMatchObject({ exclude_public_owners: true, approved: true });
  });

  it("(0014) the card shows the PUBLIC-owner rule; editing prefills it and a change is a diff row", async () => {
    const user = userEvent.setup();
    const v1 = row({ exclude_public_owners: true });
    stubFetch("SUPER_ADMIN", api([v1], activeOf(v1)));
    renderWithClient(<SettingsView />);
    const card = await screen.findByTestId("target-card");
    expect(within(card).getByTestId("public-owners-value")).toHaveTextContent("국·공유지 소유자 제외");
    await user.click(within(card).getByRole("button", { name: "목표 동의율 수정" }));
    const dlg = await screen.findByRole("dialog", { name: "목표 동의율 수정" });
    const box = within(dlg).getByRole("checkbox", { name: /국·공유지 소유자\(재산관리청/ });
    expect(box).toBeChecked(); // the approved version's own choice
    const diff = within(dlg).getByTestId("target-diff");
    expect(diff).toHaveTextContent("바뀐 항목 없음");
    await user.click(box);
    const changed = within(diff).getByRole("row", { name: /국·공유지 소유자/ });
    expect(changed).toHaveAttribute("data-changed", "true");
    expect(changed).toHaveTextContent("국·공유지 소유자 포함 (재산관리청 각각 1인, 법령 기본)");
  });

  it("(0013) edit: the approved choice is prefilled, shown on the card, and a change is a diff row", async () => {
    const user = userEvent.setup();
    const v1 = row({ land_include_building_lots: false });
    stubFetch("SUPER_ADMIN", api([v1], activeOf(v1)));
    renderWithClient(<SettingsView />);
    const card = await screen.findByTestId("target-card");
    expect(within(card).getByTestId("land-lots-value")).toHaveTextContent("건물이 없는 토지만");
    await user.click(within(card).getByRole("button", { name: "목표 동의율 수정" }));
    const dlg = await screen.findByRole("dialog", { name: "목표 동의율 수정" });
    const diff = within(dlg).getByTestId("target-diff");
    expect(diff).toHaveTextContent("바뀐 항목 없음");
    await user.click(within(dlg).getByRole("checkbox", { name: /건물이 서 있는 필지의 토지 소유자도/ }));
    const changed = within(diff).getByRole("row", { name: /토지 동의율 대상 필지/ });
    expect(changed).toHaveAttribute("data-changed", "true");
    expect(changed).toHaveTextContent("건물이 없는 토지만");
    expect(changed).toHaveTextContent("건물이 서 있는 필지의 토지 소유자 포함");
  });

  it("area requirement 'yes' explains why it cannot be approved and blocks 저장 후 승인 (draft still possible)", async () => {
    const user = userEvent.setup();
    const calls = stubFetch("SUPER_ADMIN", api([], PROVISIONAL, (c) => (c.method === "PUT" ? json(row({ approved: false, area_requirement_applies: true, target_ratio: "3/4" }), 201) : undefined)));
    renderWithClient(<SettingsView />);
    await user.click(await screen.findByRole("button", { name: "설정하기" }));
    const dlg = await screen.findByRole("dialog", { name: "목표 동의율 설정" });
    await fillAll(user, dlg);
    await user.click(within(dlg).getByRole("radio", { name: "적용" }));
    expect(within(dlg).getByTestId("area-warning")).toHaveTextContent("면적 기준 동의율은 아직 구현되지 않아 이 설정은 승인할 수 없습니다");
    expect(within(dlg).getByTestId("area-warning")).toHaveTextContent("토지 면적 동의율");
    expect(within(dlg).getByRole("button", { name: "저장 후 승인" })).toBeDisabled();
    await user.click(within(dlg).getByRole("button", { name: "초안 저장" }));
    const [put] = calls.of("PUT", /policies/);
    expect(put!.body).toMatchObject({ area_requirement_applies: true, approved: false, change_reason: "최초 설정" });
    expect(await screen.findByTestId("target-notice")).toHaveTextContent("초안으로 저장했습니다");
  });

  it("저장 후 승인: second confirmation with the consequence, then one PUT (approved, exact fraction, reason, version guard)", async () => {
    const user = userEvent.setup();
    const calls = stubFetch("SUPER_ADMIN", api([], PROVISIONAL, (c) => (c.method === "PUT" ? json(row({ target_ratio: "3/4", change_reason: "최초 설정" }), 201) : undefined)));
    renderWithClient(<SettingsView />);
    await user.click(await screen.findByRole("button", { name: "설정하기" }));
    const dlg = await screen.findByRole("dialog", { name: "목표 동의율 설정" });
    await fillAll(user, dlg);
    await user.click(within(dlg).getByRole("button", { name: "저장 후 승인" }));
    const confirm = await screen.findByRole("alertdialog");
    expect(confirm).toHaveTextContent(TARGET_APPROVE_CONSEQUENCE);
    expect(confirm).toHaveTextContent("새 목표 동의율: 75% 이상 (3/4)");
    expect(calls.of("PUT", /policies/)).toHaveLength(0); // not before the second confirmation
    await user.click(within(confirm).getByRole("button", { name: "승인 확인" }));
    const puts = calls.of("PUT", /policies/);
    expect(puts).toHaveLength(1);
    expect(puts[0]!.body).toEqual({
      target_ratio: "3/4", target_op: "GTE", joint_rep_threshold: "1/2", area_requirement_applies: false,
      // (0012) no land target typed -> none sent (the land rate then has no target)
      land_target_ratio: null, land_target_op: null, land_count_each_coowner: false,
      // (0013) the 토지 population: parcels without a building unless explicitly ticked
      land_include_building_lots: false,
      // (0014) PUBLIC owners counted (statute) unless explicitly ticked
      exclude_public_owners: false,
      law_refs: [{ law: "시험용 법령", article: null, note: null, url: null }],
      approved: true, change_reason: "최초 설정", expected_latest_version: 0, based_on_version: null,
    });
    expect(await screen.findByTestId("target-notice")).toHaveTextContent("목표 동의율을 75% 이상 (3/4)(으)로 설정했습니다");
  });

  it("edit: prefilled ONLY from the approved version (labelled), reason empty, diff highlighted, change notice", async () => {
    const user = userEvent.setup();
    const v1 = row();
    const calls = stubFetch("SUPER_ADMIN", api([v1], activeOf(v1), (c) => (c.method === "PUT" ? json(row({ version: 2, target_ratio: "3/4", change_reason: "목표 변경", based_on_version: 1 }), 201) : undefined)));
    renderWithClient(<SettingsView />);
    const card = await screen.findByTestId("target-card");
    expect(within(card).getByTestId("target-value")).toHaveTextContent("약 66.67% 이상 (2/3)");
    expect(within(card).getByText(/승인됨 · 정책 버전 1/)).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: /시험용 법령 제1조/ })).toHaveAttribute("rel", "noopener noreferrer");
    expect(within(card).getByText("처음 설정")).toBeInTheDocument();

    await user.click(within(card).getByRole("button", { name: "목표 동의율 수정" }));
    const dlg = await screen.findByRole("dialog", { name: "목표 동의율 수정" });
    expect(within(dlg).getByText("이전 버전 값", { selector: "span" })).toBeInTheDocument();
    expect(within(dlg).getByLabelText("시작 값")).toHaveValue("1");
    expect(within(dlg).getByLabelText("목표 동의율 분자")).toHaveValue("2");
    expect(within(dlg).getByLabelText("목표 동의율 분모")).toHaveValue("3");
    expect(within(dlg).getByLabelText(REASON)).toHaveValue("");
    const diff = within(dlg).getByTestId("target-diff");
    expect(diff).toHaveTextContent("바뀐 항목 없음");

    await user.type(within(dlg).getByLabelText(/퍼센트로 입력/), "75");
    await user.click(within(dlg).getByRole("button", { name: "분수로 바꾸기" }));
    expect(diff).toHaveTextContent("1개 항목 변경");
    const changed = within(diff).getByRole("row", { name: /목표 동의율/ });
    expect(changed).toHaveAttribute("data-changed", "true");
    expect(changed).toHaveTextContent("75% 이상 (3/4)");
    expect(within(diff).getByRole("row", { name: /공유 대표 기준/ })).toHaveAttribute("data-changed", "false");

    await user.type(within(dlg).getByLabelText(REASON), "목표 변경");
    await user.click(within(dlg).getByRole("button", { name: "저장 후 승인" }));
    const confirm = await screen.findByRole("alertdialog");
    expect(confirm).toHaveTextContent("현재 승인된 목표: 약 66.67% 이상 (2/3) (버전 1)");
    await user.click(within(confirm).getByRole("button", { name: "승인 확인" }));
    const [put] = calls.of("PUT", /policies/);
    expect(put!.body).toMatchObject({ target_ratio: "3/4", approved: true, expected_latest_version: 1, based_on_version: 1, change_reason: "목표 변경" });
    expect(await screen.findByTestId("target-notice")).toHaveTextContent("목표 동의율이 약 66.67% 이상 (2/3) → 75% 이상 (3/4)(으)로 바뀌었습니다");
  });

  it("concurrent edit: a 409 says so and offers to reload", async () => {
    const user = userEvent.setup();
    const v1 = row();
    stubFetch("SUPER_ADMIN", api([v1], activeOf(v1), (c) => (c.method === "PUT" ? json({ detail: "policy changed" }, 409) : undefined)));
    renderWithClient(<SettingsView />);
    await user.click(await screen.findByRole("button", { name: "목표 동의율 수정" }));
    const dlg = await screen.findByRole("dialog", { name: "목표 동의율 수정" });
    await user.type(within(dlg).getByLabelText(REASON), "동시 수정");
    await user.click(within(dlg).getByRole("button", { name: "초안 저장" }));
    expect(await within(dlg).findByText(/다른 사용자가 그사이 새 정책 버전을 저장했습니다/)).toBeInTheDocument();
    await user.click(within(dlg).getByRole("button", { name: "최신 상태 불러오기" }));
    expect(await within(dlg).findByText(/최신 상태를 불러왔습니다/)).toBeInTheDocument();
  });

  it("a pending draft is shown and approved from the card after the confirmation", async () => {
    const user = userEvent.setup();
    const v1 = row();
    const v2 = row({ version: 2, approved: false, approved_by_email: null, approved_at: null, target_ratio: "3/4", change_reason: "검토용 초안" });
    const calls = stubFetch("SUPER_ADMIN", api([v2, v1], activeOf(v1), (c) => (c.method === "POST" ? json({ ...v2, approved: true }) : undefined)));
    renderWithClient(<SettingsView />);
    const pending = await screen.findByTestId("target-pending");
    expect(pending).toHaveTextContent("승인 대기 중인 초안 — 정책 버전 2");
    expect(pending).toHaveTextContent("75% 이상 (3/4)");
    expect(pending).toHaveTextContent("사유: 검토용 초안");
    await user.click(within(pending).getByRole("button", { name: "초안 승인 (버전 2)" }));
    const confirm = await screen.findByRole("alertdialog");
    expect(confirm).toHaveTextContent(TARGET_APPROVE_CONSEQUENCE);
    await user.click(within(confirm).getByRole("button", { name: "승인 확인" }));
    expect(calls.of("POST", /policies\/2\/approve$/)).toHaveLength(1);
    expect(await screen.findByTestId("target-notice")).toHaveTextContent("→ 75% 이상 (3/4)");
  });
});

describe("dashboard summary", () => {
  function show(role: string, items: unknown[], active: unknown) {
    stubFetch(role, api(items, active));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <TargetRateSummary />
      </QueryClientProvider>,
    );
  }

  it("approved target, version, basis and a settings link for SUPER_ADMIN", async () => {
    const v1 = row({ target_ratio: "3/4" });
    show("SUPER_ADMIN", [v1], activeOf(v1));
    const box = await screen.findByTestId("target-summary");
    expect(await within(box).findByText("75% 이상 (3/4)")).toBeInTheDocument();
    expect(box).toHaveTextContent("정책 버전 1");
    expect(box).toHaveTextContent("근거 시험용 법령 제1조");
    expect(within(box).getByRole("link", { name: "목표 동의율 보기·수정" })).toHaveAttribute("href", "/admin/settings#target-rate");
  });

  it("(0012) both targets: 건물 and 토지 (or 미설정 in words)", async () => {
    const v1 = row({ target_ratio: "3/4", land_target_ratio: "3/10", land_target_op: "GTE" });
    show("ADMIN", [v1], activeOf(v1));
    const box = await screen.findByTestId("target-summary");
    expect(await within(box).findByTestId("summary-building-target")).toHaveTextContent("75% 이상 (3/4)");
    expect(within(box).getByTestId("summary-land-target")).toHaveTextContent("30% 이상 (3/10) · 소유자 수 기준");
    // (0013) which parcels the land rate covers
    expect(within(box).getByTestId("summary-land-lots")).toHaveTextContent("건물이 없는 토지만");
  });

  it("(0013) the summary says when the owners of lots under buildings are included", async () => {
    const v1 = row({ target_ratio: "3/4", land_include_building_lots: true });
    show("ADMIN", [v1], activeOf(v1));
    expect(await screen.findByTestId("summary-land-lots")).toHaveTextContent("건물이 서 있는 필지의 토지 소유자 포함");
  });

  it("(0012) an approved policy without a land target says so", async () => {
    const v1 = row({ target_ratio: "3/4" });
    show("ADMIN", [v1], activeOf(v1));
    expect(await screen.findByTestId("summary-land-target")).toHaveTextContent("미설정 — 토지 동의율은 잠정입니다");
  });

  it("empty state; other roles get no settings link", async () => {
    show("READ_ONLY", [], PROVISIONAL);
    expect(await screen.findByText("목표 동의율이 아직 설정되지 않았습니다")).toBeInTheDocument();
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByText(/최고관리자가 시스템 설정에서 정합니다/)).toBeInTheDocument();
  });
});
