"use client";

/**
 * (0012) Per-OWNER consent entry inside one voter unit: one select per owner (entered once, counted
 * in every population the owner belongs to) and, for a 공유 (multi-owner) unit, the result DERIVED by
 * the server from the members ("공유 2/3명 동의 · 기준 4분의 3 이상 → 미확인"). The unit result is
 * never edited directly. Shared by 세대 목록, 단독·건물/토지 목록 and the map panel.
 */
import { IntentLabel, IntentSelect } from "@/components/admin/IntentSelect";
import {
  POPULATION_LABEL,
  jointLine,
  type Capabilities,
  type ConsentRow,
  type Intent,
  type UnitRow,
  type useSetConsent,
} from "@/lib/consents";
import { cn } from "@/lib/utils";

type Editor = ReturnType<typeof useSetConsent>;

export function memberName(m: ConsentRow, mask?: (s: string) => string): string {
  const n = m.display_name ?? "소유자";
  return m.is_provisional || !mask ? n : mask(n);
}

/** The derived result of a unit as a small labelled line (screen readers get words, not colour). */
export function UnitResult({ unit, className }: { unit: UnitRow; className?: string }) {
  const joint = unit.owner_count > 1;
  return (
    <p data-testid={`unit-result-${unit.voter_id}`} className={cn("text-xs", className)}>
      <span className="font-medium">{POPULATION_LABEL[unit.population]} 단위 결과: </span>
      <IntentLabel intent={unit.result} />
      {joint && <span className="ml-1 text-muted-foreground">({jointLine(unit)})</span>}
      {unit.excluded && <span className="ml-1 text-muted-foreground">· 분모 제외(소재불명)</span>}
    </p>
  );
}

export function MemberConsent({
  unit,
  editor,
  caps,
  label,
  mask,
  chosen,
  onChosen,
}: {
  unit: UnitRow;
  editor: Editor;
  caps: Capabilities;
  /** the row's label for aria ("101호") */
  label: string;
  mask?: (s: string) => string;
  /** an intent chosen here, shown until a refetch brings a newer version */
  chosen?: Record<string, { intent: Intent; version: number }>;
  onChosen?: (ownerId: string, intent: Intent, version: number) => void;
}) {
  const many = unit.members.length > 1;
  return (
    <div className="space-y-1.5">
      {unit.members.map((m) => {
        const pick = chosen?.[m.owner_id] && chosen[m.owner_id]!.version >= (m.version ?? 0) ? chosen[m.owner_id]!.intent : null;
        const who = memberName(m, mask);
        return (
          <div key={m.owner_id} className={cn(many && "rounded-md border border-border p-1.5")}>
            {many && <p className="mb-1 text-xs font-medium">{who}</p>}
            <IntentSelect
              aria-label={many ? `${label} ${who} 동의 상태` : `${label} 동의 상태`}
              value={pick ?? m.intent}
              disabled={!caps.data || m.version === null}
              busy={editor.busy.has(`${m.owner_id}:intent`)}
              onChange={(intent) => {
                if (m.version !== null) onChosen?.(m.owner_id, intent, m.version);
                editor.submit(m, { intent });
              }}
            />
            {editor.notices.has(m.owner_id) && (
              <p className="mt-1 text-xs font-medium text-consent-pending-text">검증이 해제되었습니다. 다시 검증해야 공식 동의율에 반영됩니다.</p>
            )}
          </div>
        );
      })}
      {many ? (
        <UnitResult unit={unit} />
      ) : (
        <p className="text-xs text-muted-foreground">한 번 입력하면 이 소유자의 건물·토지 동의율에 함께 반영됩니다.</p>
      )}
    </div>
  );
}
