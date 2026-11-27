"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { AssetConsentTable } from "@/components/admin/StandaloneView";
import { UnitsView } from "@/components/admin/UnitsView";
import { useAllUnits } from "@/lib/assets";
import { useLandOnlyParcels, useStandaloneBuildings } from "@/lib/standalone";

export type OwnersTab = "units" | "buildings" | "land";
const TABS: [OwnersTab, string][] = [
  ["units", "공동주택 호"],
  ["buildings", "단독·건물"],
  ["land", "토지만"],
];
const ALL = { owner: "all" as const, intent: "" as const };
const ONE = { q: "", sort: "", page: 1, pageSize: 1 };

export const asTab = (v: string | null): OwnersTab => (v === "buildings" || v === "land" ? v : "units");

/** Counts only, across the three tabs: 호 · 건물 · 토지 with their unassigned owners, and 동의. */
function SummaryStrip() {
  const u = useAllUnits(ONE, ALL).data?.summary;
  const b = useStandaloneBuildings(ONE, ALL).data?.summary;
  const l = useLandOnlyParcels(ONE, ALL).data?.summary;
  const n = (v: number | undefined) => (v === undefined ? "…" : v.toLocaleString("ko-KR"));
  const agree = u && b && l ? u.agree + b.agree + l.agree : undefined;
  return (
    <p data-testid="owners-summary" className="flex flex-wrap gap-x-4 gap-y-1 text-sm font-medium tabular-nums">
      <span>호 {n(u?.units)} · 소유자 미지정 {n(u?.owner_missing)}</span>
      <span>건물 {n(b?.buildings)} · 미지정 {n(b?.owner_missing)}</span>
      <span>토지 {n(l?.parcels)} · 미지정 {n(l?.owner_missing)}</span>
      <span>동의 {n(agree)}</span>
    </p>
  );
}

/**
 * (P) 세대·건물 소유자/동의 — one menu, three tabs. The tab lives in the URL (?tab=units|buildings|land) so
 * it can be linked and survives a reload; /admin/standalone redirects here.
 */
export function OwnersConsentView() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const tab = asTab(params.get("tab"));
  function go(t: OwnersTab) {
    const q = new URLSearchParams(params.toString());
    if (t === "units") q.delete("tab");
    else q.set("tab", t);
    const s = q.toString();
    router.replace(s ? `${pathname}?${s}` : pathname, { scroll: false });
  }
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-semibold">세대·건물 소유자/동의</h1>
      <SummaryStrip />
      <div role="tablist" aria-label="대상 종류" className="flex gap-2 overflow-x-auto border-b border-border">
        {TABS.map(([k, l]) => (
          <button
            key={k}
            id={`owners-tab-${k}`}
            type="button"
            role="tab"
            aria-selected={tab === k}
            aria-controls="owners-tabpanel"
            onClick={() => go(k)}
            className={`-mb-px min-h-11 shrink-0 border-b-2 px-3 text-sm font-semibold ${tab === k ? "border-primary text-primary" : "border-transparent text-muted-foreground"}`}
          >
            {l}
          </button>
        ))}
      </div>
      <div id="owners-tabpanel" role="tabpanel" aria-labelledby={`owners-tab-${tab}`}>
        {tab === "units" ? (
          <UnitsView embedded />
        ) : (
          <div className="space-y-3">
            <p className="max-w-prose text-sm text-muted-foreground">
              {tab === "buildings"
                ? "호 목록이 없는 건축물(단독주택·다가구·근린생활시설 등)입니다. 건물에 임시 소유자를 만들면 아직 소유자가 없는 그 건물의 필지도 같은 임시 소유자로 묶여 한 명의 동의 대상이 됩니다. 건물과 토지의 소유자가 다르면 '소유자 지정'으로 각각 지정하세요."
                : "건축물이 없는 토지입니다(기본: 지목 '대'). 도로·국공유 토지는 소유자 종류를 공공(PUBLIC)으로 지정하세요."}
            </p>
            <AssetConsentTable key={tab} kind={tab === "buildings" ? "buildings" : "parcels"} />
          </div>
        )}
      </div>
    </div>
  );
}
