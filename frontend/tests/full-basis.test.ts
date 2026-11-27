import { describe, expect, it } from "vitest";
import { dashFullBasis, type DashRate } from "@/lib/dashboard";
import { formatShare, fullBasisCounts, lowerBoundRate, populationFigures, type PopulationSummary } from "@/lib/public";

/** (S, full basis) the one derivation behind every population figure on both dashboards. */
const REAL = { agree: 116, disagree: 16, pending: 4, unknown: 1 }; // the user's real 건물 numbers

const shown = (b: ReturnType<typeof fullBasisCounts>) =>
  (["agree", "disagree", "pending", "unknown"] as const).map((k) => formatShare(b.shares[k], b.counts[k]));
const sumOf = (xs: string[]) => xs.reduce((s, x) => s + Number(x.replace("%", "")), 0);

describe("fullBasisCounts", () => {
  it("PROVISIONAL with unassigned assets: 미확인 = unknown + unassigned, total = denominator_all", () => {
    const b = fullBasisCounts({ status: "PROVISIONAL", counts: REAL, unassigned: 108, rateAll: 116 / 245 });
    expect(b.full).toBe(true);
    expect(b.counts).toEqual({ agree: 116, disagree: 16, pending: 4, unknown: 109 });
    expect([b.ownerKnown, b.unassigned, b.total]).toEqual([137, 108, 245]);
    expect(shown(b)).toEqual(["47.3%", "6.5%", "1.6%", "44.5%"]);
    // 동의's share is the headline itself
    expect(formatShare(b.shares.agree, 116)).toBe("47.3%");
  });

  it("the 토지 case 2 of 11", () => {
    const b = fullBasisCounts({ status: "PROVISIONAL", counts: { agree: 2, disagree: 0, pending: 0, unknown: 1 }, unassigned: 8, rateAll: 2 / 11 });
    expect(b.total).toBe(11);
    expect(shown(b)).toEqual(["18.2%", "0.0%", "0.0%", "81.8%"]);
  });

  it("shares are rounded each on its own: the sum is 100.0 within rounding (never off by more than 0.05 per cell)", () => {
    const cases = [
      [116, 16, 4, 109],
      [1, 1, 1, 0],
      [33, 33, 33, 1],
      [7, 13, 29, 951],
      [1, 2, 3, 4],
    ];
    for (const [a, d, p, u] of cases) {
      const b = fullBasisCounts({ status: "PROVISIONAL", counts: { agree: a!, disagree: d!, pending: p!, unknown: u! }, unassigned: 0, rateAll: null });
      const s = sumOf(shown(b));
      expect(Math.abs(s - 100)).toBeLessThanOrEqual(0.2 + 1e-9);
    }
  });

  it("never 0.0% for a non-zero count: '0.1% 미만'; a real 0 stays 0.0%", () => {
    const b = fullBasisCounts({ status: "PROVISIONAL", counts: { agree: 1, disagree: 0, pending: 0, unknown: 2000 }, unassigned: 0, rateAll: null });
    expect(formatShare(b.shares.agree, 1)).toBe("0.1% 미만");
    expect(formatShare(b.shares.disagree, 0)).toBe("0.0%");
    expect(formatShare(null, 3)).toBe("");
  });

  it("zero population: no share at all (never 0% of nothing)", () => {
    const b = fullBasisCounts({ status: "UNAVAILABLE", counts: { agree: 0, disagree: 0, pending: 0, unknown: 0 }, unassigned: 0, rateAll: null });
    expect(b.total).toBe(0);
    expect(Object.values(b.shares)).toEqual([null, null, null, null]);
  });

  it("owner-known basis unchanged when OFFICIAL, nothing unassigned, unknown (null), hidden ({lt}) or rate_all withheld", () => {
    const variants = [
      { status: "OFFICIAL" as const, unassigned: 108, rateAll: 0.47 },
      { status: "PROVISIONAL" as const, unassigned: 0, rateAll: 0.84 },
      { status: "PROVISIONAL" as const, unassigned: null, rateAll: null },
      { status: "PROVISIONAL" as const, unassigned: undefined, rateAll: undefined },
      { status: "PROVISIONAL" as const, unassigned: { suppressed: true as const, lt: 5 }, rateAll: null },
      { status: "PROVISIONAL" as const, unassigned: 108, rateAll: null },
      { status: "UNAVAILABLE" as const, unassigned: 108, rateAll: 0 },
    ];
    for (const v of variants) {
      const b = fullBasisCounts({ ...v, counts: REAL });
      expect(b.full).toBe(false);
      expect(b.counts).toEqual(REAL);
      expect(b.total).toBe(137);
      expect(b.unassigned).toBe(0);
    }
  });

  it("a hidden cell: no total, no shares, never folded", () => {
    const b = fullBasisCounts({
      status: "PROVISIONAL", counts: { agree: 45, disagree: { suppressed: true, lt: 5 }, pending: 10, unknown: 3 }, unassigned: 108, rateAll: 0.2,
    });
    expect(b.full).toBe(false);
    expect([b.total, b.ownerKnown]).toEqual([null, null]);
    expect(b.counts.unknown).toBe(3);
    expect(Object.values(b.shares)).toEqual([null, null, null, null]);
  });
});

describe("lowerBoundRate / populationFigures / dashFullBasis", () => {
  const pop = (o: Partial<PopulationSummary>): PopulationSummary => ({
    population: "BUILDING", voter_units: 137, counts: { ...REAL }, intent_rate: 116 / 137, official_rate: null, status: "PROVISIONAL",
    target_ratio: null, target: null, additional_needed: null, trend: [], provisional_reasons: [], ...o,
  });

  it("public: figures follow the headline (lower bound -> full basis; otherwise voter_units as sent)", () => {
    const p = pop({ unassigned_assets: 108, rate_all: 116 / 245 });
    expect(lowerBoundRate(p)).toBeCloseTo(116 / 245);
    expect(populationFigures(p).voterUnits).toBe(245);
    expect(populationFigures(p).counts.unknown).toBe(109);
    const q = pop({ unassigned_assets: { suppressed: true, lt: 5 }, rate_all: null });
    expect(lowerBoundRate(q)).toBeNull();
    expect(populationFigures(q).voterUnits).toBe(137);
    const hidden = pop({ voter_units: null, counts: { agree: 45, disagree: { suppressed: true, lt: 5 }, pending: 10, unknown: 0 } });
    expect(populationFigures(hidden).voterUnits).toBeNull(); // "—", never a guessed total
  });

  it("admin: the dashboard rate goes through the same helper", () => {
    const r: DashRate = {
      population: "BUILDING", denominator: 137, counts_by_result: { AGREE: 116, DISAGREE: 16, PENDING: 4, UNKNOWN: 1 }, intent_agree: 116,
      intent_rate: 116 / 137, official_agree: 0, official_rate: null, provisional: true, reasons: [], target: null, target_reached: null,
      additional_needed: null, unassigned_assets: 108, denominator_all: 245, rate_all: 116 / 245,
    };
    const b = dashFullBasis(r);
    expect([b.full, b.total, b.counts.unknown]).toEqual([true, 245, 109]);
    expect(dashFullBasis({ ...r, provisional: false }).full).toBe(false); // OFFICIAL
    expect(dashFullBasis({ ...r, denominator: 0, counts_by_result: { AGREE: 0, DISAGREE: 0, PENDING: 0, UNKNOWN: 0 } }).full).toBe(false); // UNAVAILABLE
  });
});
