import { Building2, DoorOpen, Home, Info, LandPlot, LayoutGrid, UserPlus, Users, type LucideIcon } from "lucide-react";
import { PRIVACY_NOTE, formatCount, formatNumber, isSuppressed, populationFigures, type Count, type PublicSummary } from "@/lib/public";

/** A count that may be suppressed ("N 미만") or withheld (null -> "—"). */
export function CountValue({ value }: { value: Count | null }) {
  if (value === null) {
    return (
      <span role="img" aria-label="표시하지 않음" title="표시하지 않음">
        —
      </span>
    );
  }
  if (isSuppressed(value)) {
    const text = formatCount(value);
    return (
      <span role="img" aria-label={`${text}, ${PRIVACY_NOTE}`} title={PRIVACY_NOTE}>
        {text}
      </span>
    );
  }
  return <span>{formatCount(value)}</span>;
}

interface Kpi {
  key: string;
  label: string;
  Icon: LucideIcon;
  /** a withheld count (null -> "—" 표시하지 않음) */
  count?: Count | null;
  /** a register total (null -> "—" 확인되지 않음, with "n건 미확인" when some buildings lack it) */
  total?: number | null;
  unknown?: number;
  /** a short ⓘ note shown under the value (never a tooltip only) */
  note?: string;
}

/** (I) the register figures are not the actual number of households */
export const REGISTER_NOTE = "대장에 0 또는 빈 값인 단독주택이 있어 실제 세대수와 다를 수 있습니다";

/**
 * The KPI row: who is counted and how big the area is. 세대수 and 가구수 are separate register
 * figures (다가구 = 가구수); null = unknown: "—" and, when some buildings lack the value, "n건 미확인"
 * — a partial sum is never shown as a total. A real 0 stays 0.
 */
export function KpiCards({ data }: { data: PublicSummary }) {
  const kpis: Kpi[] = [
    // (0012) per population, never combined; (S, full basis) the same population as the headline: while it is the
    // lower bound, the owner-unknown assets are counted in (one 미확인 owner each) — no extra line on the public page
    { key: "target-building", label: "건물 동의 대상", Icon: Users, count: populationFigures(data.building).voterUnits },
    { key: "target-land", label: "토지 동의 대상", Icon: Users, count: populationFigures(data.land).voterUnits },
    { key: "extra-building", label: "건물 추가 필요 동의", Icon: UserPlus, count: data.building.additional_needed },
    { key: "extra-land", label: "토지 추가 필요 동의", Icon: UserPlus, count: data.land.additional_needed },
    { key: "parcels", label: "전체 필지", Icon: LandPlot, total: data.parcels },
    { key: "buildings", label: "전체 건축물", Icon: Building2, total: data.buildings },
    {
      key: "households",
      label: "건축물대장 기준 세대수",
      Icon: Home,
      total: data.households,
      unknown: data.households_unknown_buildings,
      note:
        (data.households_zero_buildings ?? 0) > 0
          ? `${REGISTER_NOTE} (0으로 적힌 건축물 ${formatNumber(data.households_zero_buildings!)}개)`
          : REGISTER_NOTE,
    },
    { key: "dwellings", label: "건축물대장 기준 가구수", Icon: DoorOpen, total: data.dwellings, unknown: data.dwellings_unknown_buildings, note: REGISTER_NOTE },
    {
      key: "units",
      label: "전유부(호) 수",
      Icon: LayoutGrid,
      total: data.exclusive_units ?? null,
      note:
        data.exclusive_units == null
          ? "호 목록을 아직 가져오지 않았습니다"
          : `호 목록을 가져온 건축물 ${formatNumber(data.exclusive_units_buildings ?? 0)}개 기준 · 주거용이 아닌 호가 포함될 수 있음`,
    },
  ];

  return (
    <ul aria-label="대상 규모" className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
      {kpis.map(({ key, label, Icon, count, total, unknown, note }) => (
        <li key={key} className="rounded-xl border border-pub-border bg-pub-surface p-4">
          <p className="flex items-center gap-2 text-sm font-semibold text-pub-muted">
            <Icon aria-hidden="true" className="h-4 w-4 shrink-0 text-pub-accent" />
            {label}
          </p>
          <p className="mt-1.5 text-2xl font-bold tabular-nums text-pub-ink">
            {count !== undefined ? (
              <CountValue value={count} />
            ) : total === null || total === undefined ? (
              <span role="img" aria-label="확인되지 않음" title="확인되지 않음">
                —
              </span>
            ) : (
              formatNumber(total)
            )}
          </p>
          {count === undefined && (total === null || total === undefined) && (unknown ?? 0) > 0 && (
            <p className="mt-0.5 text-xs text-pub-muted">{formatNumber(unknown!)}건 미확인</p>
          )}
          {note && (
            <p className="mt-1.5 flex gap-1 text-sm leading-snug text-pub-muted">
              <Info aria-hidden="true" className="mt-px h-3.5 w-3.5 shrink-0" />
              <span>{note}</span>
            </p>
          )}
        </li>
      ))}
    </ul>
  );
}
