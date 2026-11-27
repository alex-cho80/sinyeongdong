/** (P) duplicate_owner_names: a warning (never a blocker) with masked names, linked to 소유자 관리,
 * and a dashboard 해야 할 일 item. */
import { describe, expect, it } from "vitest";
import { workItems } from "@/components/admin/DashboardView";
import { columnsFor, linkFor } from "@/lib/validation";

describe("(P) duplicate owner names", () => {
  it("validation list shows the masked name and the count, links to 소유자 관리", () => {
    expect(columnsFor("duplicate_owner_names").map((c) => c.key)).toEqual(["display_name", "owner_count"]);
    expect(linkFor("duplicate_owner_names")).toEqual({ href: "/admin/owners", label: "소유자 관리" });
  });

  it("dashboard work item counts them and is hidden from older backends", () => {
    const base = {
      connections: [], counts_by_source: { MOCK: 0, IMPORT: 0, API: 0, MANUAL: 0 }, counts_by_source_detail: { parcels: {}, buildings: {} },
      unclassified_buildings: 0, unmatched_parcels: 0, boundary: "UNAVAILABLE", latest_snapshot: null,
    };
    const w = { parcel_list_status: "CONFIRMED", units_without_owner: 0, validation_warnings: 0, validation_blockers: 0 };
    const items = workItems({ ...base, work: { ...w, duplicate_owner_names: 2 } } as never);
    const it2 = items.find((i) => i.key === "duplicates")!;
    expect([it2.label, it2.done, it2.detail, it2.href]).toEqual(["중복 의심 소유자(이름 같음) 확인", false, "2건", "/admin/owners"]);
    expect(workItems({ ...base, work: { ...w, duplicate_owner_names: 0 } } as never).find((i) => i.key === "duplicates")!.done).toBe(true);
    expect(workItems({ ...base, work: w } as never).find((i) => i.key === "duplicates")).toBeUndefined();
  });
});
