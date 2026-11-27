"use client";

/**
 * (0012) 소유자 관리: one owner's own consent (entered once) and the voter units it counts in — 건물
 * and/or 토지 — with each unit's derived result. The select edits the same owner consent as every other
 * screen (PUT /api/admin/consents/owners/{id}, version, history). Owner contact is never read here.
 */
import { IntentLabel, IntentSelect } from "@/components/admin/IntentSelect";
import { PopulationChips, UnitResult, memberSelectLabel, populationLine } from "@/components/admin/MemberConsent";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "@/lib/api";
import { capabilitiesFor, populationsOf, useOwnerUnits, useSetConsent, type UnitRow } from "@/lib/consents";
import { useSession } from "@/lib/session";

function unitPlace(u: UnitRow): string {
  return [u.jibun, u.building_name, [u.dong, u.ho].filter(Boolean).join(" ") || null].filter(Boolean).join(" · ") || "—";
}

/** Compact read-only cell for the owners list: the owner's intent and the rates it counts in. */
export function OwnerConsentCell({ ownerId }: { ownerId: string }) {
  const q = useOwnerUnits(ownerId);
  if (q.isLoading) return <span className="text-xs text-muted-foreground">불러오는 중…</span>;
  if (q.isError) return <span className="text-xs text-danger">확인하지 못함</span>;
  const d = q.data!;
  const pops = populationsOf(d.units);
  if (pops.length === 0) return <span className="text-xs text-muted-foreground">동의 대상 아님</span>;
  return (
    <div className="space-y-1" data-testid={`owner-consent-${ownerId}`}>
      <IntentLabel intent={d.consent.intent} />
      <PopulationChips pops={pops} className="flex" />
    </div>
  );
}

export function OwnerConsentPanel({ ownerId, name }: { ownerId: string; name: string }) {
  const { user } = useSession();
  const caps = capabilitiesFor(user?.role);
  const q = useOwnerUnits(ownerId);
  const editor = useSetConsent();
  const c = q.data?.consent;
  const units = q.data?.units ?? [];
  const pops = q.data ? populationsOf(units) : undefined;
  const line = populationLine(pops);
  const busy = editor.busy.has(`${ownerId}:intent`);

  return (
    <section aria-labelledby="owner-consent-h" className="space-y-2" data-testid="owner-consent-panel">
      <h3 id="owner-consent-h" className="text-base font-semibold">
        동의
      </h3>
      {q.isLoading ? (
        <Skeleton className="h-20 w-full" />
      ) : q.isError ? (
        <p role="alert" className="text-sm text-danger">
          {q.error instanceof ApiError && q.error.status === 404 ? "소유자를 찾을 수 없습니다." : "동의 정보를 불러오지 못했습니다."}
        </p>
      ) : c ? (
        <div className="space-y-3 rounded-md border border-border bg-surface p-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-medium">반영 동의율</span>
            <PopulationChips pops={pops} />
          </div>
          {units.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              이 소유자는 아직 어떤 동의 대상에도 속하지 않습니다. 편입 필지 목록 안의 소유 정보(건물·전유부·토지)를 추가하면 동의를 입력할 수 있습니다.
            </p>
          ) : (
            <>
              <div className="max-w-xs">
                <IntentSelect aria-label={memberSelectLabel(name)} value={c.intent} disabled={!caps.data || c.version === null} busy={busy}
                  onChange={(intent) => editor.submit(c, { intent })} />
              </div>
              {busy && <p className="text-xs text-muted-foreground">저장 중…</p>}
              {c.version === null && <p className="text-xs text-muted-foreground">재계산 후 입력할 수 있습니다.</p>}
              {!caps.data && <p className="text-xs text-muted-foreground">현재 권한으로는 동의 상태를 바꿀 수 없습니다.</p>}
              {line && <p className="text-xs text-muted-foreground">{line}</p>}
              {editor.notices.has(ownerId) && (
                <p className="text-xs font-medium text-consent-pending-text">검증이 해제되었습니다. 다시 검증해야 공식 동의율에 반영됩니다.</p>
              )}
              <ul aria-label="이 소유자가 속한 동의 대상" className="space-y-1.5">
                {units.map((u) => (
                  <li key={u.voter_id} className="rounded-md border border-border p-2 text-sm">
                    <p className="font-medium">{unitPlace(u)}</p>
                    <UnitResult unit={u} />
                  </li>
                ))}
              </ul>
            </>
          )}
          <p aria-live="polite" className="sr-only">
            {editor.announcement.text}
          </p>
        </div>
      ) : null}
    </section>
  );
}
