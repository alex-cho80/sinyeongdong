import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ConsentSummaryStrip } from "@/components/admin/ConsentSummaryStrip";
import { applyDeltas, normalizeSummary } from "@/lib/consents";

describe("normalizeSummary: an undetermined count is never 0", () => {
  it("missing counts render — not 0", () => {
    const s = normalizeSummary({ provisional: true, denominator: null });
    render(<ConsentSummaryStrip summary={s} />);
    for (const i of ["AGREE", "DISAGREE", "PENDING", "UNKNOWN"]) expect(screen.getByTestId(`summary-${i}`)).toHaveTextContent("—");
    expect(screen.queryByText("0")).toBeNull();
  });

  it("real 0 renders 0 while a null count stays unknown", () => {
    const s = normalizeSummary({ counts_by_intent: { AGREE: 0, DISAGREE: null, PENDING: 2 }, provisional: true });
    render(<ConsentSummaryStrip summary={s} />);
    expect(screen.getByTestId("summary-AGREE")).toHaveTextContent(/^0$/);
    expect(screen.getByTestId("summary-DISAGREE")).toHaveTextContent("—");
    expect(screen.getByTestId("summary-UNKNOWN")).toHaveTextContent("—");
    expect(screen.getByTestId("summary-PENDING")).toHaveTextContent("2");
  });

  it("optimistic deltas never turn an unknown count into a number", () => {
    const s = normalizeSummary({ counts_by_intent: { AGREE: 1, DISAGREE: null }, provisional: true })!;
    const next = applyDeltas(s, [{ from: "AGREE", to: "DISAGREE" }])!;
    expect(next.counts.AGREE).toBe(0);
    expect(next.counts.DISAGREE).toBeNull();
  });
});
