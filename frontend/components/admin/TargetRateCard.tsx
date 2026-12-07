"use client";

/**
 * 목표 동의율 card at the top of 시스템 설정 → 산정(동의) 정책 (item N). Shows the APPROVED target
 * (what the calculation uses), the newest pending draft, and opens the guided dialog. Every save is
 * a new immutable version; only SUPER_ADMIN approves (the backend enforces both).
 */
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CircleCheck, FilePen, Target } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { ConfirmDialog } from "@/components/admin/ConfirmDialog";
import { TargetRateDialog, type TargetSaved } from "@/components/admin/TargetRateDialog";
import { Button } from "@/components/ui/button";
import { apiFetch } from "@/lib/api";
import { formatDateTime } from "@/lib/public";
import { hasRole, useSession } from "@/lib/session";
import { invalidateAfterPolicy, isHttpUrl, settingsErrorMessage, type LawRef, type PoliciesResponse, type PolicyRow } from "@/lib/settings";
import {
  COOWNER_WORD,
  LAND_LOTS_WORD,
  PUBLIC_OWNERS_WORD,
  TARGET_APPROVE_CONSEQUENCE,
  parseFrac,
  rowBuildingTargets,
  rowInterimTarget,
  rowLandTarget,
  rowTarget,
  targetState,
} from "@/lib/targetRate";

const AFTER_APPROVE =
  "산정 결과를 새 정책 버전 기준으로 다시 계산했습니다. 다른 잠정 사유가 남아 있으면 동의율은 계속 '잠정'이며, 주민 화면의 목표 비율은 공식 동의율이 산정된 뒤에 표시됩니다.";

function sameTarget(a: PolicyRow | null, b: PolicyRow): boolean {
  if (!a) return false;
  const x = parseFrac(a.target_ratio);
  const y = parseFrac(b.target_ratio);
  const xi = parseFrac(a.interim_target_ratio ?? null);
  const yi = parseFrac(b.interim_target_ratio ?? null);
  // (0017) the interim (1차) target counts too: both absent, or the same exact fraction
  const sameInterim = (!xi && !yi) || (!!xi && !!yi && xi.num * yi.den === yi.num * xi.den);
  // compare as exact fractions (2/4 == 1/2) and the comparison operator
  return !!x && !!y && x.num * y.den === y.num * x.den && a.target_op === b.target_op && sameInterim;
}

/** The message shown after a save/approval (the target change is called out explicitly). */
export function savedNotice(s: TargetSaved): { text: string; changed: boolean } {
  const { row, previous } = s;
  if (!row.approved) return { text: `정책 버전 ${row.version}을(를) 초안으로 저장했습니다. 승인 전에는 산정에 쓰이지 않습니다.`, changed: false };
  if (!previous) return { text: `목표 동의율을 ${rowBuildingTargets(row)}(으)로 설정했습니다 (정책 버전 ${row.version}). ${AFTER_APPROVE}`, changed: true };
  if (sameTarget(previous, row)) return { text: `정책 버전 ${row.version}을(를) 승인했습니다. 목표 동의율은 그대로 ${rowBuildingTargets(row)}입니다. ${AFTER_APPROVE}`, changed: false };
  return { text: `목표 동의율이 ${rowBuildingTargets(previous)} → ${rowBuildingTargets(row)}(으)로 바뀌었습니다 (정책 버전 ${previous.version} → ${row.version}). ${AFTER_APPROVE}`, changed: true };
}

function Refs({ refs }: { refs: LawRef[] | null }) {
  if (!refs || refs.length === 0) return <>—</>;
  return (
    <ul className="space-y-0.5">
      {refs.map((r, i) => {
        if (typeof r === "string") return <li key={i}>{r}</li>;
        const label = [r.law, r.article].filter(Boolean).join(" ");
        return (
          <li key={i}>
            {r.url && isHttpUrl(r.url) ? (
              <a href={r.url} target="_blank" rel="noopener noreferrer" className="text-primary underline-offset-4 hover:underline">
                {label}
                <span className="sr-only"> (새 창)</span>
              </a>
            ) : (
              label
            )}
            {r.note && <span className="text-muted-foreground"> — {r.note}</span>}
          </li>
        );
      })}
    </ul>
  );
}

export function TargetRateCard({ data }: { data: PoliciesResponse }) {
  const qc = useQueryClient();
  const { user } = useSession();
  const isSuper = hasRole(user, "SUPER_ADMIN");
  const { approved, pending } = targetState(data);
  const [dialog, setDialog] = useState<{ source: number | null } | null>(null);
  const [notice, setNotice] = useState<{ text: string; changed: boolean } | null>(null);
  const [approving, setApproving] = useState(false);
  const [approveError, setApproveError] = useState<string | null>(null);

  function done(s: TargetSaved) {
    setDialog(null);
    setApproving(false);
    const n = savedNotice(s);
    setNotice(n);
    toast.success(s.row.approved ? `정책 버전 ${s.row.version}을(를) 승인했습니다.` : `정책 버전 ${s.row.version}을(를) 초안으로 저장했습니다.`);
  }

  const approve = useMutation({
    mutationFn: (v: number) => apiFetch<PolicyRow>(`/api/admin/policies/${v}/approve`, { method: "POST" }),
    onSuccess: (row) => {
      invalidateAfterPolicy(qc);
      done({ row, previous: approved });
    },
    onError: (e) => setApproveError(settingsErrorMessage(e)),
  });

  const pendingBlocked = pending ? (pending.target_ratio == null ? "목표 동의율이 비어 있는 초안이라 승인할 수 없습니다. 고쳐서 새 버전을 만드세요." : pending.area_requirement_applies ? "면적 요건을 적용한 초안이라 승인할 수 없습니다 (면적 기준 판정 미구현)." : null) : null;

  return (
    <section id="target-rate" aria-labelledby="target-h" data-testid="target-card" className="scroll-mt-20 rounded-2xl border border-pub-border bg-pub-surface p-5 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <h2 id="target-h" className="flex items-center gap-2 text-lg font-bold text-pub-ink">
          <Target aria-hidden="true" className="h-5 w-5 text-pub-accent" />
          목표 동의율
        </h2>
        {approved && isSuper && (
          <Button type="button" className="min-h-11" onClick={() => setDialog({ source: approved.version })}>
            목표 동의율 수정
          </Button>
        )}
      </div>

      {approved ? (
        <div className="mt-3 space-y-3">
          <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            {approved.interim_target_ratio && <span className="text-sm font-semibold text-pub-muted">2차(최종) 목표</span>}
            <span data-testid="target-value" className="text-3xl font-bold tabular-nums text-pub-ink">
              {rowTarget(approved)}
            </span>
            <span className="inline-flex items-center gap-1 rounded-full bg-consent-agree-soft px-2.5 py-0.5 text-xs font-semibold text-consent-agree-text">
              <CircleCheck aria-hidden="true" className="h-3.5 w-3.5" />
              승인됨 · 정책 버전 {approved.version}
            </span>
          </p>
          <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-[auto_1fr]">
            <dt className="text-muted-foreground">대상</dt>
            <dd>건물 동의율 (건물·호 소유자)</dd>
            <dt className="text-muted-foreground">1차 목표 (건물)</dt>
            <dd data-testid="interim-target-value">{rowInterimTarget(approved)}</dd>
            <dt className="text-muted-foreground">토지 동의율 목표</dt>
            <dd data-testid="land-target-value">
              {rowLandTarget(approved)} · {COOWNER_WORD[approved.land_count_each_coowner ? "true" : "false"]}
            </dd>
            <dt className="text-muted-foreground">토지 동의율 대상 필지</dt>
            <dd data-testid="land-lots-value">{LAND_LOTS_WORD[approved.land_include_building_lots ? "true" : "false"]}</dd>
            <dt className="text-muted-foreground">국·공유지 소유자</dt>
            <dd data-testid="public-owners-value">{PUBLIC_OWNERS_WORD[approved.exclude_public_owners ? "true" : "false"]}</dd>
            <dt className="text-muted-foreground">승인</dt>
            <dd>
              {formatDateTime(approved.approved_at)} · {approved.approved_by_email ?? "—"}
            </dd>
            <dt className="text-muted-foreground">근거 법령</dt>
            <dd>
              <Refs refs={approved.law_refs} />
            </dd>
            {approved.change_reason && (
              <>
                <dt className="text-muted-foreground">변경 사유</dt>
                <dd className="whitespace-pre-wrap break-words">{approved.change_reason}</dd>
              </>
            )}
          </dl>
        </div>
      ) : (
        <div data-testid="target-empty" className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-dashed border-pub-border bg-pub-bg p-4">
          <div>
            <p className="font-semibold text-pub-ink">목표 동의율이 아직 설정되지 않았습니다</p>
            <p className="mt-1 text-sm text-pub-muted">설정·승인하기 전에는 목표 달성 여부를 판단하지 않고, 동의율은 &lsquo;잠정&rsquo;으로만 표시됩니다.</p>
          </div>
          {isSuper && (
            <Button type="button" className="min-h-11" onClick={() => setDialog({ source: null })}>
              설정하기
            </Button>
          )}
        </div>
      )}

      {pending && (
        <div data-testid="target-pending" className="mt-4 rounded-xl border border-consent-pending bg-consent-pending-soft p-4 text-sm">
          <p className="flex items-center gap-2 font-semibold text-consent-pending-text">
            <FilePen aria-hidden="true" className="h-4 w-4" />
            승인 대기 중인 초안 — 정책 버전 {pending.version}
          </p>
          <p className="mt-1 text-pub-ink">
            목표 동의율 {rowBuildingTargets(pending)} · 토지 동의율 목표 {rowLandTarget(pending)} · 공유 대표 기준 {pending.joint_rep_threshold} · 면적 요건 {pending.area_requirement_applies ? "적용" : "적용하지 않음"}
          </p>
          {(pending.created_by_email || pending.change_reason) && (
            <p className="mt-1 break-words text-muted-foreground">
              {pending.created_by_email && <>작성 {pending.created_by_email}</>}
              {pending.created_by_email && pending.change_reason && " · "}
              {pending.change_reason && <>사유: {pending.change_reason}</>}
            </p>
          )}
          {isSuper && (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Button type="button" size="sm" className="min-h-11" disabled={pendingBlocked !== null} onClick={() => {
                setApproveError(null);
                setApproving(true);
              }}>
                {`초안 승인 (버전 ${pending.version})`}
              </Button>
              <Button type="button" size="sm" variant="outline" className="min-h-11" onClick={() => setDialog({ source: pending.version })}>
                이 초안에서 고쳐 새 버전 만들기
              </Button>
              {pendingBlocked && <span className="text-xs text-muted-foreground">{pendingBlocked}</span>}
            </div>
          )}
        </div>
      )}

      {notice && (
        <p role="status" data-testid="target-notice" className={notice.changed ? "mt-4 rounded-md border border-pub-accent bg-pub-accentSoft px-3 py-2 text-sm font-medium text-pub-ink" : "mt-4 text-sm text-muted-foreground"}>
          {notice.text}
        </p>
      )}

      {dialog && <TargetRateDialog data={data} initialSource={dialog.source} onClose={() => setDialog(null)} onSaved={done} />}

      <ConfirmDialog
        open={approving && pending !== null}
        title={`초안 버전 ${pending?.version ?? ""}을(를) 승인할까요?`}
        confirmLabel="승인 확인"
        busy={approve.isPending}
        error={approveError}
        onClose={() => setApproving(false)}
        onConfirm={() => pending && pending.target_ratio != null && approve.mutate(pending.version)}
      >
        <p className="font-medium text-foreground">{TARGET_APPROVE_CONSEQUENCE}</p>
        {pending && <p>새 목표 동의율: {rowBuildingTargets(pending)}</p>}
        {approved && <p>현재 승인된 목표: {rowBuildingTargets(approved)} (정책 버전 {approved.version})</p>}
      </ConfirmDialog>
    </section>
  );
}
