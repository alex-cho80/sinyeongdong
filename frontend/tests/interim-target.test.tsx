/**
 * (0017) Optional INTERIM (1차) 건물 target next to the FINAL (2차) one. Values are TEST inputs (the product
 * never suggests or seeds a target): 51/100 and 3/4 here stand for whatever the approved policy says.
 */
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SettingsView } from "@/components/admin/SettingsView";
import { TargetRateSummary } from "@/components/admin/TargetRateSummary";
import { ConsentHero } from "@/components/public/ConsentHero";
import { RateBar } from "@/components/public/RateBar";
import { setCsrfToken } from "@/lib/api";
import { interimTargetOf, type PopulationSummary } from "@/lib/public";
import { interimError, rowBuildingTargets, rowInterimTarget } from "@/lib/targetRate";
import { json, stubFetch, type Call } from "./admin-mock";
import { renderWithClient } from "./render";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), message: vi.fn() }, Toaster: () => null }));
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }));

beforeEach(() => setCsrfToken(null));
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const FINAL = { num: 3, den: 4, op: "GTE" as const };
const INTERIM = { num: 51, den: 100, op: "GTE" as const };

const building = (over: Partial<PopulationSummary> = {}): PopulationSummary => ({
  population: "BUILDING", voter_units: 90, counts: { agree: 40, disagree: 20, pending: 15, unknown: 15 }, intent_rate: 0.444,
  official_rate: null, status: "PROVISIONAL", target_ratio: null, target: FINAL, interim_target: INTERIM, additional_needed: null,
  intent_rate_band: null, trend: [], provisional_reasons: [], suppressed: false, ...over,
});
const LAND: PopulationSummary = {
  population: "LAND", voter_units: 20, counts: { agree: 8, disagree: 4, pending: 4, unknown: 4 }, intent_rate: 0.4,
  official_rate: null, status: "PROVISIONAL", target_ratio: null, target: { num: 3, den: 10, op: "GTE" }, additional_needed: null,
  intent_rate_band: null, trend: [], provisional_reasons: [], suppressed: false,
};
const hero = (b: PopulationSummary) =>
  render(<ConsentHero building={b} land={LAND} states={{ BUILDING: "rate", LAND: "rate" }} />);

describe("public hero: two building targets", () => {
  it("two markers labelled 1차 / 2차 from the data, both targets in the 목표 block, aria names both", () => {
    hero(building());
    const col = screen.getByTestId("hero-BUILDING");
    expect(within(col).getByTestId("interim-target-marker")).toHaveTextContent(/^1차 목표: 51%$/);
    expect(within(col).getByTestId("target-marker")).toHaveTextContent(/^2차 목표: 75%$/);
    // the gauge labels carry both targets (red, bold); the big right-hand block is not shown with two targets
    expect(within(col).queryByTestId("target-block-BUILDING")).toBeNull();
    expect(within(col).getByTestId("interim-target-marker").querySelector("p")!.className).toMatch(/text-red-600/);
    expect(within(col).getByTestId("interim-target-marker").querySelector("p")!.className).toMatch(/font-bold/);
    expect(within(col).getByTestId("target-marker").querySelector("p")!.className).toMatch(/text-red-600/);
    const bar = within(col).getByRole("progressbar");
    expect(bar).toHaveAttribute("aria-valuetext", "44.4%, 1차 목표 51% 이상, 2차 목표 75% 이상");
    // marker positions follow the data
    expect(within(col).getByTestId("interim-target-marker")).toHaveStyle({ left: "51%" });
    expect(within(col).getByTestId("target-marker")).toHaveStyle({ left: "75%" });
  });

  it("other values come from the data (nothing hard-coded)", () => {
    hero(building({ target: { num: 2, den: 3, op: "GT" }, interim_target: { num: 1, den: 2, op: "GT" } }));
    const col = screen.getByTestId("hero-BUILDING");
    expect(within(col).getByTestId("interim-target-marker")).toHaveTextContent("1차 목표: 50%");
    expect(within(col).getByTestId("target-marker")).toHaveTextContent("2차 목표: 약 66.7%");
    expect(within(col).getByRole("progressbar")).toHaveAttribute("aria-valuetext", expect.stringContaining("1차 목표 50% 초과, 2차 목표 약 66.7% 초과"));
  });

  it("null interim target: exactly the old single 목표 marker and block", () => {
    hero(building({ interim_target: null }));
    const col = screen.getByTestId("hero-BUILDING");
    expect(within(col).queryByTestId("interim-target-marker")).toBeNull();
    expect(within(col).getByTestId("target-marker")).toHaveTextContent(/^목표 75%$/);
    expect(within(col).getByTestId("target-percent-BUILDING")).toHaveTextContent(/^75%$/);
    expect(within(col).queryByTestId("target-staged-BUILDING")).toBeNull();
    expect(within(col).getByRole("progressbar")).toHaveAttribute("aria-valuetext", "44.4%, 목표 75% 이상");
    expect(col).not.toHaveTextContent("1차");
  });

  it("absent key (older API) and an inconsistent interim (>= final, or no final) are ignored", () => {
    const { interim_target: _drop, ...old } = building();
    void _drop;
    expect(interimTargetOf(old)).toBeNull();
    expect(interimTargetOf(building({ interim_target: { num: 3, den: 4, op: "GTE" } }))).toBeNull();
    expect(interimTargetOf(building({ target: null }))).toBeNull();
    hero(building({ target: null }));
    expect(screen.queryByTestId("interim-target-marker")).toBeNull();
    expect(screen.queryByText(/1차/)).toBeNull();
  });

  it("an OFFICIAL figure: the final-target verdict is labelled 2차; no interim verdict on the public page", () => {
    hero(building({ status: "OFFICIAL", official_rate: 0.6, target_ratio: 0.75, additional_needed: 14 }));
    const col = screen.getByTestId("hero-BUILDING");
    expect(within(col).getByTestId("target-gap")).toHaveTextContent("2차 목표까지 15.0%p");
    expect(col).not.toHaveTextContent("1차 목표 도달");
  });

  it("the land column never shows an interim target", () => {
    hero(building());
    const land = screen.getByTestId("hero-LAND");
    expect(within(land).queryByTestId("interim-target-marker")).toBeNull();
    expect(land).not.toHaveTextContent("1차");
  });
});

describe("admin RateBar: optional interim marker", () => {
  it("draws the interim marker only next to a final target", () => {
    const { rerender } = render(<RateBar label="건물" basis="정의" rate={0.4} target={0.75} targetLabel="2차 75%" interimTarget={0.51} interimLabel="1차 51%" />);
    expect(screen.getByTestId("interim-target-marker")).toHaveTextContent("1차 51%");
    expect(screen.getByTestId("target-marker")).toHaveTextContent("2차 75%");
    rerender(<RateBar label="건물" basis="정의" rate={0.4} target={null} interimTarget={0.51} />);
    expect(screen.queryByTestId("interim-target-marker")).toBeNull();
  });
});

describe("admin dashboard card: both building targets", () => {
  const RATE = (population: string, over: Record<string, unknown> = {}) => ({
    population, denominator: 10, counts_by_result: { AGREE: 4, DISAGREE: 1, PENDING: 0, UNKNOWN: 5 }, intent_agree: 4,
    intent_rate: 0.4, official_agree: 0, official_rate: null, provisional: true, reasons: [], target: null,
    target_reached: null, additional_needed: null, joint_units: 0, joint_partial: 0, ...over,
  });
  const PUB = {
    as_of: null, updated_at: null, parcels: 0, buildings: 0, households: null, households_unknown_buildings: 0, dwellings: null,
    dwellings_unknown_buildings: 0, building: building({ status: "UNAVAILABLE" }), land: LAND, by_housing_type: [], data_source: "REAL", basis_note: "x",
  };
  async function dash(b: Record<string, unknown>) {
    const { DashboardView } = await import("@/components/admin/DashboardView");
    stubFetch("ADMIN", (c) => {
      if (c.path === "/api/admin/dashboard")
        return json({ connections: [], counts_by_source: {}, counts_by_source_detail: { parcels: {}, buildings: {} }, unclassified_buildings: 0,
          unmatched_parcels: 0, boundary: "UNAVAILABLE",
          latest_snapshot: { as_of: "2026-11-20", created_at: "2026-11-26T03:04:00Z", policy_version: 2, provisional: b.provisional,
            building_rate: RATE("BUILDING", b), land_rate: RATE("LAND"), unverified_asset_count: 0 } });
      if (c.path === "/api/public/summary") return json(PUB);
      return undefined;
    });
    renderWithClient(<DashboardView />);
    return screen.findByTestId("dash-rate-BUILDING");
  }

  it("provisional: two markers, both targets named, no verdict", async () => {
    const b = await dash({ provisional: true, target: FINAL, interim_target: INTERIM });
    expect(within(b).getByTestId("interim-target-marker")).toHaveTextContent("1차 51%");
    expect(within(b).getByTestId("target-marker")).toHaveTextContent("2차 75%");
    expect(within(b).getByTestId("rate-verdict-BUILDING")).toHaveTextContent(
      "잠정 — 1차 목표 51% 이상 (100분의 51), 2차 목표 75% 이상 (4분의 3). 잠정이라 도달 여부는 판정하지 않습니다.");
  });

  it("official: each target's verdict under the final-target rule", async () => {
    const b = await dash({ provisional: false, official_rate: 0.6, official_agree: 6, target: FINAL, target_reached: false, additional_needed: 2,
      interim_target: INTERIM, interim_target_reached: true, interim_additional_needed: 0 });
    expect(within(b).getByTestId("rate-verdict-BUILDING")).toHaveTextContent(
      "공식 동의율 60.0% · 1차 목표 51% 이상 (100분의 51) 도달 · 2차 목표까지 2단위 더 필요");
  });

  it("no interim target: the old single marker and wording", async () => {
    const b = await dash({ provisional: true, target: FINAL });
    expect(within(b).queryByTestId("interim-target-marker")).toBeNull();
    expect(within(b).getByTestId("target-marker")).toHaveTextContent("목표 75%");
    expect(within(b).getByTestId("rate-verdict-BUILDING")).toHaveTextContent("잠정 — 목표 75% 이상 (4분의 3), 잠정이라");
  });
});

// ---- admin settings ------------------------------------------------------------------------------
const PROVISIONAL = { version: 0, approved: false, provisional: true, target_ratio: null, target_op: "GTE", joint_rep_threshold: { num: 1, den: 2 }, area_requirement_applies: false };
const row = (over: Record<string, unknown> = {}) => ({
  id: "p", version: 1, approved: true, approved_by_email: "super@example.org", approved_at: "2026-11-20T01:00:00Z",
  target_ratio: "3/4", target_op: "GTE", joint_rep_threshold: "1/2", area_requirement_applies: false, created_at: "2026-11-20T00:00:00Z",
  law_refs: [{ law: "시험용 법령", article: "제1조", note: null, url: null }], land_count_each_coowner: false,
  created_by_email: "super@example.org", change_reason: "처음 설정", based_on_version: null, ...over,
});
const activeOf = (r: ReturnType<typeof row>) => ({ version: r.version, approved: true, provisional: false, target_ratio: { num: 3, den: 4 }, target_op: "GTE", joint_rep_threshold: { num: 1, den: 2 }, area_requirement_applies: false });
function api(items: unknown[], active: unknown, extra?: (c: Call) => Response | undefined) {
  return (c: Call) => {
    const r = extra?.(c);
    if (r) return r;
    if (c.path === "/api/admin/policies" && c.method === "GET") return json({ active, items });
    if (c.path === "/api/super/users") return json({ items: [], total: 0 });
    return undefined;
  };
}
const REASON = "변경 사유 (필수, 500자 이하)";

async function fillAll(user: ReturnType<typeof userEvent.setup>, dlg: HTMLElement) {
  await user.type(within(dlg).getByLabelText("목표 동의율 분자"), "3");
  await user.type(within(dlg).getByLabelText("목표 동의율 분모"), "4");
  await user.click(within(dlg).getByRole("radio", { name: /^이상/ }));
  await user.type(within(dlg).getByLabelText("공유 대표 기준 분자"), "1");
  await user.type(within(dlg).getByLabelText("공유 대표 기준 분모"), "2");
  await user.click(within(dlg).getByRole("radio", { name: "적용하지 않음" }));
  await user.click(within(dlg).getByRole("radio", { name: /^토지 공유자는 1인으로/ }));
  await user.type(within(dlg).getByLabelText("법령명 1"), "시험용 법령");
  await user.type(within(dlg).getByLabelText(REASON), "1차 목표 추가");
}

describe("helpers", () => {
  it("interim validation: optional, a valid fraction, strictly below the final target", () => {
    expect(interimError("", "", { num: 3, den: 4 })).toBeNull();
    expect(interimError("51", "100", { num: 3, den: 4 })).toBeNull();
    expect(interimError("3", "4", { num: 3, den: 4 })).toBe("1차 목표는 최종(2차) 목표 동의율보다 작아야 합니다.");
    expect(interimError("4", "5", { num: 3, den: 4 })).toBe("1차 목표는 최종(2차) 목표 동의율보다 작아야 합니다.");
    expect(interimError("1", "2", null)).toBe("1차 목표를 쓰려면 최종(2차) 목표 동의율도 입력하세요.");
    expect(interimError("5", "", { num: 3, den: 4 })).toMatch(/분자와 분모/);
  });

  it("row texts", () => {
    const r = row({ interim_target_ratio: "51/100" }) as never;
    expect(rowInterimTarget(r)).toBe("51% 이상 (51/100)");
    expect(rowBuildingTargets(r)).toBe("1차 51% 이상 (51/100) · 2차 75% 이상 (3/4)");
    expect(rowBuildingTargets(row() as never)).toBe("75% 이상 (3/4)");
    expect(rowInterimTarget(row() as never)).toBe("미설정");
  });
});

describe("목표 동의율 dialog: 1차 목표(건물)", () => {
  it("empty by default; refused when not below the final target; sent exactly when valid", async () => {
    const user = userEvent.setup();
    const calls = stubFetch("SUPER_ADMIN", api([], PROVISIONAL, (c) => (c.method === "PUT" ? json(row({ interim_target_ratio: "51/100" }), 201) : undefined)));
    renderWithClient(<SettingsView />);
    await user.click(await screen.findByRole("button", { name: "설정하기" }));
    const dlg = await screen.findByRole("dialog", { name: "목표 동의율 설정" });
    expect(within(dlg).getByLabelText("1차 목표(건물) 분자")).toHaveValue("");
    expect(within(dlg).getByLabelText("1차 목표(건물) 분모")).toHaveValue("");
    await fillAll(user, dlg);
    await user.type(within(dlg).getByLabelText("1차 목표(건물) 분자"), "3");
    await user.type(within(dlg).getByLabelText("1차 목표(건물) 분모"), "4");
    await user.click(within(dlg).getByRole("button", { name: "초안 저장" }));
    expect(within(dlg).getByText("1차 목표는 최종(2차) 목표 동의율보다 작아야 합니다.")).toBeInTheDocument();
    expect(calls.of("PUT", /policies/)).toHaveLength(0);
    await user.clear(within(dlg).getByLabelText("1차 목표(건물) 분자"));
    await user.clear(within(dlg).getByLabelText("1차 목표(건물) 분모"));
    await user.type(within(dlg).getByLabelText("1차 목표(건물) 분자"), "51");
    await user.type(within(dlg).getByLabelText("1차 목표(건물) 분모"), "100");
    expect(within(dlg).getByText("= 51%")).toBeInTheDocument();
    await user.click(within(dlg).getByRole("button", { name: "저장 후 승인" }));
    const confirm = await screen.findByRole("alertdialog");
    expect(confirm).toHaveTextContent("새 1차 목표(건물): 51% 이상 (51/100)");
    await user.click(within(confirm).getByRole("button", { name: "승인 확인" }));
    const [put] = calls.of("PUT", /policies/);
    expect(put!.body).toMatchObject({ target_ratio: "3/4", interim_target_ratio: "51/100", approved: true });
  });

  it("without it the request carries no interim target at all (never defaulted)", async () => {
    const user = userEvent.setup();
    const calls = stubFetch("SUPER_ADMIN", api([], PROVISIONAL, (c) => (c.method === "PUT" ? json(row({ approved: false }), 201) : undefined)));
    renderWithClient(<SettingsView />);
    await user.click(await screen.findByRole("button", { name: "설정하기" }));
    const dlg = await screen.findByRole("dialog", { name: "목표 동의율 설정" });
    await fillAll(user, dlg);
    await user.click(within(dlg).getByRole("button", { name: "초안 저장" }));
    const [put] = calls.of("PUT", /policies/);
    expect(put!.body).not.toHaveProperty("interim_target_ratio");
  });

  it("card shows both targets; editing copies the interim target; the diff has its own row", async () => {
    const user = userEvent.setup();
    const v1 = row({ interim_target_ratio: "51/100" });
    stubFetch("SUPER_ADMIN", api([v1], activeOf(v1)));
    renderWithClient(<SettingsView />);
    const card = await screen.findByTestId("target-card");
    expect(within(card).getByTestId("target-value")).toHaveTextContent("75% 이상 (3/4)");
    expect(card).toHaveTextContent("2차(최종) 목표");
    expect(within(card).getByTestId("interim-target-value")).toHaveTextContent("51% 이상 (51/100)");
    await user.click(within(card).getByRole("button", { name: "목표 동의율 수정" }));
    const dlg = await screen.findByRole("dialog", { name: "목표 동의율 수정" });
    expect(within(dlg).getByLabelText("1차 목표(건물) 분자")).toHaveValue("51");
    expect(within(dlg).getByLabelText("1차 목표(건물) 분모")).toHaveValue("100");
    const diff = within(dlg).getByTestId("target-diff");
    expect(diff).toHaveTextContent("바뀐 항목 없음");
    await user.clear(within(dlg).getByLabelText("1차 목표(건물) 분자"));
    await user.type(within(dlg).getByLabelText("1차 목표(건물) 분자"), "60");
    const changed = within(diff).getByRole("row", { name: /1차 목표 \(건물\)/ });
    expect(changed).toHaveAttribute("data-changed", "true");
    expect(changed).toHaveTextContent("51% 이상 (51/100)");
    expect(changed).toHaveTextContent("60% 이상 (60/100)");
  });

  it("a policy without an interim target: card says 미설정 and the diff row stays unchanged", async () => {
    const user = userEvent.setup();
    const v1 = row();
    stubFetch("SUPER_ADMIN", api([v1], activeOf(v1)));
    renderWithClient(<SettingsView />);
    const card = await screen.findByTestId("target-card");
    expect(within(card).getByTestId("interim-target-value")).toHaveTextContent("미설정");
    expect(card).not.toHaveTextContent("2차(최종) 목표");
    await user.click(within(card).getByRole("button", { name: "목표 동의율 수정" }));
    const dlg = await screen.findByRole("dialog", { name: "목표 동의율 수정" });
    const diff = within(dlg).getByTestId("target-diff");
    expect(within(diff).getByRole("row", { name: /1차 목표 \(건물\)/ })).toHaveAttribute("data-changed", "false");
  });

  it("dashboard summary shows both building targets", async () => {
    const v1 = row({ interim_target_ratio: "51/100" });
    stubFetch("ADMIN", api([v1], activeOf(v1)));
    renderWithClient(<TargetRateSummary />);
    expect(await screen.findByTestId("summary-building-target")).toHaveTextContent("1차 51% 이상 (51/100) · 2차 75% 이상 (3/4)");
  });
});
