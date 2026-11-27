"use client";

/**
 * (0012) Per-OWNER consent entry inside one voter unit: one select per owner (entered once, counted
 * in every population the owner belongs to) and, for a 공유 (multi-owner) unit, the result DERIVED by
 * the server from the members ("공유자 3명 중 2명 동의 · 대표 기준 4분의 3 이상 미달 → 미확인"). The unit
 * result is never edited directly. Shared by the 세대·건물 소유자/동의 tabs and the map panel.
 *
 * Each owner also shows the populations the consent counts in (chips 건물 / 토지) and, when the owner
 * is in both, the line saying one entry counts in both rates.
 */
import { IntentLabel, IntentSelect } from "@/components/admin/IntentSelect";
import {
  POPULATION_LABEL,
  jointLine,
  useOwnerPopulations,
  type Capabilities,
  type ConsentRow,
  type Intent,
  type Population,
  type UnitRow,
  type useSetConsent,
} from "@/lib/consents";
import { cn } from "@/lib/utils";

type Editor = ReturnType<typeof useSetConsent>;

export function memberName(m: ConsentRow, mask?: (s: string) => string): string {
  const n = m.display_name ?? "소유자";
  return m.is_provisional || !mask ? n : mask(n);
}

/** The aria label of one owner's select: "<소유자 (마스킹) 이름> 동의". */
export const memberSelectLabel = (who: string) => `${who} 동의`;

/** Chips 건물 / 토지: the rates this owner's one consent counts in. Text, never colour alone. */
export function PopulationChips({ pops, className }: { pops: Population[] | undefined; className?: string }) {
  if (pops === undefined)
    return (
      <span className={cn("text-xs text-muted-foreground", className)} aria-live="off">
        반영 동의율 확인 중…
      </span>
    );
  if (pops.length === 0) return <span className={cn("text-xs text-muted-foreground", className)}>반영되는 동의율 없음</span>;
  return (
    <span className={cn("inline-flex flex-wrap items-center gap-1", className)} data-testid="population-chips">
      <span className="sr-only">반영 동의율:</span>
      {pops.map((p) => (
        <span key={p} data-population={p}
          className="inline-flex items-center rounded-full border border-border bg-muted px-2 py-0.5 text-[11px] font-semibold text-foreground">
          {POPULATION_LABEL[p]}
        </span>
      ))}
    </span>
  );
}

/** "한 번 입력한 동의가 건물·토지 동의율에 함께 반영됩니다." (both) / one rate only. */
export function populationLine(pops: Population[] | undefined): string | null {
  if (!pops || pops.length === 0) return null;
  if (pops.length === 2) return "한 번 입력한 동의가 건물·토지 동의율에 함께 반영됩니다.";
  // (0013) "토지 소유 없음" would be wrong for a 호 owner with a 대지권: that land sits under a building and
  // is no 토지 동의율 input by default — say what counts, not what is owned
  return pops[0] === "BUILDING"
    ? "건물 동의율에만 반영됩니다 (건물이 없는 토지의 소유 없음)."
    : "토지 동의율에만 반영됩니다 (건물 소유 없음).";
}

/** The derived result of a unit as a small labelled line (screen readers get words, not colour). */
export function UnitResult({ unit, className }: { unit: UnitRow; className?: string }) {
  const joint = unit.owner_count > 1;
  return (
    <p data-testid={`unit-result-${unit.voter_id}`} className={cn("text-xs", className)}>
      <span className="font-medium">{POPULATION_LABEL[unit.population]} 단위 결과: </span>
      <IntentLabel intent={unit.result} />
      {joint && <span className="ml-1 text-muted-foreground">({jointLine(unit)})</span>}
      {unit.result === "AGREE" && !unit.official && <span className="ml-1 text-consent-pending-text">· 동의서 검증 전 (공식 미반영)</span>}
      {unit.excluded && <span className="ml-1 text-muted-foreground">· 분모 제외(소재불명)</span>}
    </p>
  );
}

export function MemberConsent({
  unit,
  editor,
  caps,
  mask,
  chosen,
  onChosen,
}: {
  unit: UnitRow;
  editor: Editor;
  caps: Capabilities;
  /** kept for callers that pass the row label; the select is labelled by the owner (see memberSelectLabel) */
  label?: string;
  mask?: (s: string) => string;
  /** an intent chosen here, shown until a refetch brings a newer version */
  chosen?: Record<string, { intent: Intent; version: number }>;
  onChosen?: (ownerId: string, intent: Intent, version: number) => void;
}) {
  const many = unit.members.length > 1;
  const pops = useOwnerPopulations(unit.members.map((m) => m.owner_id));
  return (
    <div className="space-y-1.5" data-testid={`member-consent-${unit.voter_id}`}>
      {many && (
        <p className="text-xs font-medium text-muted-foreground">공유자 {unit.members.length}명 — 공유자마다 동의를 따로 입력합니다</p>
      )}
      {unit.members.map((m) => {
        const pick = chosen?.[m.owner_id] && chosen[m.owner_id]!.version >= (m.version ?? 0) ? chosen[m.owner_id]!.intent : null;
        const who = memberName(m, mask);
        const p = pops.get(m.owner_id);
        const line = populationLine(p);
        return (
          <div key={m.owner_id} data-owner={m.owner_id} className={cn("space-y-1", many && "rounded-md border border-border p-2")}>
            <div className="flex flex-wrap items-center gap-1.5">
              {many && <span className="text-xs font-medium">{who}</span>}
              <PopulationChips pops={p} />
            </div>
            <IntentSelect
              aria-label={memberSelectLabel(who)}
              value={pick ?? m.intent}
              disabled={!caps.data || m.version === null}
              busy={editor.busy.has(`${m.owner_id}:intent`)}
              onChange={(intent) => {
                if (m.version !== null) onChosen?.(m.owner_id, intent, m.version);
                editor.submit(m, { intent });
              }}
            />
            {editor.busy.has(`${m.owner_id}:intent`) && <p className="text-xs text-muted-foreground">저장 중…</p>}
            {m.version === null && <p className="text-xs text-muted-foreground">재계산 후 입력할 수 있습니다.</p>}
            {line && <p className="text-xs text-muted-foreground">{line}</p>}
            {editor.notices.has(m.owner_id) && (
              <p className="text-xs font-medium text-consent-pending-text">검증이 해제되었습니다. 다시 검증해야 공식 동의율에 반영됩니다.</p>
            )}
          </div>
        );
      })}
      {many && <UnitResult unit={unit} />}
    </div>
  );
}
