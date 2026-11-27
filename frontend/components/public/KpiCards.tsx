import { Building2, DoorOpen, Home, LandPlot, UserPlus, Users, type LucideIcon } from "lucide-react";
import { PRIVACY_NOTE, formatCount, formatNumber, isSuppressed, type Count, type PublicSummary } from "@/lib/public";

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
}

/**
 * The KPI row: who is counted and how big the area is. 세대수 and 가구수 are separate register
 * figures (다가구 = 가구수); null = unknown: "—" and, when some buildings lack the value, "n건 미확인"
 * — a partial sum is never shown as a total. A real 0 stays 0.
 */
export function KpiCards({ data }: { data: PublicSummary }) {
  const kpis: Kpi[] = [
    { key: "target", label: "전체 동의 대상", Icon: Users, count: data.voter_units },
    { key: "extra", label: "추가 필요 동의", Icon: UserPlus, count: data.additional_needed },
    { key: "parcels", label: "전체 필지", Icon: LandPlot, total: data.parcels },
    { key: "buildings", label: "전체 건축물", Icon: Building2, total: data.buildings },
    { key: "households", label: "세대수", Icon: Home, total: data.households, unknown: data.households_unknown_buildings },
    { key: "dwellings", label: "가구수", Icon: DoorOpen, total: data.dwellings, unknown: data.dwellings_unknown_buildings },
  ];

  return (
    <ul aria-label="대상 규모" className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
      {kpis.map(({ key, label, Icon, count, total, unknown }) => (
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
        </li>
      ))}
    </ul>
  );
}
