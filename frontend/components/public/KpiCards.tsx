import { CircleCheck, CircleDashed, CircleHelp, CircleX, Clock, UserPlus, Users, type LucideIcon } from "lucide-react";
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

interface Stat {
  key: string;
  label: string;
  value: Count | null;
  Icon: LucideIcon;
  iconCls: string;
  valueCls: string;
  note?: string;
}

export function KpiCards({ data }: { data: PublicSummary }) {
  const stats: Stat[] = [
    { key: "target", label: "전체 동의 대상", value: data.voter_units, Icon: Users, iconCls: "text-primary", valueCls: "text-foreground" },
    { key: "extra", label: "추가 필요 동의", value: data.additional_needed, Icon: UserPlus, iconCls: "text-primary", valueCls: "text-foreground" },
    { key: "agree", label: "동의", value: data.counts.agree, Icon: CircleCheck, iconCls: "text-consent-agree", valueCls: "text-consent-agree-text" },
    // 동의 의사는 있으나 공유자 동의가 아직 확인되지 않은 공유 대상: 동의율에도 '동의' 칸에도 넣지 않는다
    ...(data.counts.agree_incomplete_joint !== undefined && data.counts.agree_incomplete_joint !== 0
      ? [
          {
            key: "agree_incomplete_joint",
            label: "공유자 동의 확인 중",
            value: data.counts.agree_incomplete_joint,
            Icon: CircleDashed,
            iconCls: "text-consent-agree",
            valueCls: "text-foreground",
            note: "공유자 동의 수 확인 전이라 동의율 미반영",
          },
        ]
      : []),
    { key: "disagree", label: "비동의", value: data.counts.disagree, Icon: CircleX, iconCls: "text-consent-disagree", valueCls: "text-consent-disagree-text" },
    { key: "pending", label: "보류", value: data.counts.pending, Icon: Clock, iconCls: "text-consent-pending", valueCls: "text-consent-pending-text" },
    { key: "unknown", label: "미확인", value: data.counts.unknown, Icon: CircleHelp, iconCls: "text-consent-unknown", valueCls: "text-consent-unknown-text" },
  ];
  // 세대수 and 가구수 are separate register figures (다가구 = 가구수). null = unknown: "—" and,
  // when some buildings lack the value, "n건 미확인" — a partial sum is never shown as a total.
  const totals: { label: string; value: number | null; unknown?: number }[] = [
    { label: "전체 필지", value: data.parcels },
    { label: "전체 건축물", value: data.buildings },
    { label: "세대수", value: data.households, unknown: data.households_unknown_buildings },
    { label: "가구수", value: data.dwellings, unknown: data.dwellings_unknown_buildings },
  ];

  return (
    <>
      <ul aria-label="동의 현황" className="grid grid-cols-2 gap-3 md:grid-cols-3">
        {stats.map(({ key, label, value, Icon, iconCls, valueCls, note }) => (
          <li key={key} className="rounded-lg border border-border bg-surface p-4 shadow-sm">
            <div className="flex items-center gap-2 text-sm font-medium text-muted-foreground">
              <Icon aria-hidden="true" className={`h-4 w-4 shrink-0 ${iconCls}`} />
              <span>{label}</span>
            </div>
            <p className={`mt-2 text-2xl font-bold tabular-nums ${valueCls}`}>
              <CountValue value={value} />
            </p>
            {note && <p className="mt-1 text-xs text-muted-foreground">{note}</p>}
          </li>
        ))}
      </ul>
      <dl aria-label="대상 규모" className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {totals.map((t) => (
          <div key={t.label} className="rounded-lg border border-border bg-surface p-3 text-center shadow-sm">
            <dt className="text-xs font-medium text-muted-foreground">{t.label}</dt>
            <dd className="mt-1 text-lg font-bold tabular-nums">
              {t.value === null ? (
                <span role="img" aria-label="확인되지 않음" title="확인되지 않음">
                  —
                </span>
              ) : (
                formatNumber(t.value)
              )}
            </dd>
            {t.value === null && (t.unknown ?? 0) > 0 && (
              <dd className="text-xs text-muted-foreground">{formatNumber(t.unknown!)}건 미확인</dd>
            )}
          </div>
        ))}
      </dl>
    </>
  );
}
