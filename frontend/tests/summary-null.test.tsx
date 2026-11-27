import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ConsentSummaryStrip } from "@/components/admin/ConsentSummaryStrip";
import { normalizeSummary } from "@/lib/consents";

describe("normalizeSummary (0012, two rates): an undetermined count is never 0", () => {
  it("a missing rate block says it cannot be computed; nothing is rendered as 0", () => {
    const s = normalizeSummary({ provisional: true, building_rate: null, land_rate: null });
    render(<ConsentSummaryStrip summary={s} />);
    expect(screen.getAllByText(/산정할 수 없습니다/)).toHaveLength(2);
    expect(screen.queryByText("0")).toBeNull();
    expect(screen.queryByText(/0(\.0)?%/)).toBeNull();
  });

  it("real 0 renders 0 while a null count stays unknown, per population", () => {
    const s = normalizeSummary({
      provisional: true,
      building_rate: { counts_by_result: { AGREE: 0, DISAGREE: null, PENDING: 2 }, provisional: true },
      land_rate: { counts_by_result: { AGREE: 3, DISAGREE: 0, PENDING: 0, UNKNOWN: 1 }, provisional: true, intent_rate_float: 0.75 },
    });
    render(<ConsentSummaryStrip summary={s} />);
    expect(screen.getByTestId("summary-BUILDING-AGREE")).toHaveTextContent(/^0$/);
    expect(screen.getByTestId("summary-BUILDING-DISAGREE")).toHaveTextContent("—");
    expect(screen.getByTestId("summary-BUILDING-UNKNOWN")).toHaveTextContent("—");
    expect(screen.getByTestId("summary-BUILDING-PENDING")).toHaveTextContent("2");
    expect(screen.getByTestId("intent-rate-BUILDING")).toHaveTextContent("산정 불가");
    expect(screen.getByTestId("summary-LAND-AGREE")).toHaveTextContent("3");
    expect(screen.getByTestId("intent-rate-LAND")).toHaveTextContent("75.0%");
  });

  it("a provisional rate never shows an official figure or a verdict", () => {
    const s = normalizeSummary({
      provisional: true,
      building_rate: { provisional: true, official_rate_float: 0.9, target_reached: true, additional_needed: 0, target: { num: 3, den: 4, op: "GTE" } },
      land_rate: null,
    })!;
    expect(s.building!.officialRate).toBeNull();
    expect(s.building!.targetReached).toBeNull();
    expect(s.building!.target).toEqual({ num: 3, den: 4, op: "GTE" });
  });
});
