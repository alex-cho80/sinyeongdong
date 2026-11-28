"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { ApiError, apiFetch } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import { formatNumber } from "@/lib/public";
import { hasRole, useSession } from "@/lib/session";

type Status = "OK" | "MISMATCH" | "NOT_FOUND" | "EXPECTED_NONE" | "NOT_CHECKED";
type Verdict = "CONSISTENT" | "FILE_ONLY" | "SOURCE_CONFLICT" | "API_ONLY" | "CHECK_FAILED";
interface Check {
  status: Status;
  reason: string | null;
}
export interface VerifyIssue {
  pnu: string;
  jibun: string;
  verdict: Verdict;
  verdict_reasons: string[];
  note?: string;
  checks: Record<"land" | "cadastre" | "address" | "building" | "import", Check>;
  hints?: { kind: string; alt_pnu: string; alt_lot: string }[];
}
interface ApiOnlyItem {
  kind: "building" | "lot";
  pnu: string;
  jibun: string | null;
  register_id: string;
  from_pnu: string | null;
  reason: string;
}
interface Proposal {
  remove: { pnu: string; jibun: string }[];
  hold: { pnu: string; jibun: string; reasons: string[] }[];
  add_buildings: { pnu: string; jibun: string | null; register_id: string }[];
  add_lots: { pnu: string; jibun: string; register_ids: string[]; from_pnus: string[] }[];
}
export interface VerifyRun {
  run_id: string;
  created_at: string;
  status: string;
  targets: number;
  summary: {
    verdicts: Record<Verdict, number>;
    checks: Record<string, Partial<Record<Status, number>>>;
    external_calls_total: number;
    sources: Record<string, { available: boolean; disabled: boolean; error: string | null }>;
    import: { district_parcels: number; distinct_pnus: number; not_from_batch: number; malformed_pnus: number };
  };
  issues: VerifyIssue[];
  api_only: ApiOnlyItem[];
  proposal: Proposal | null;
  proposal_hash: string | null;
  applied_batch_id: string | null;
  /** PNUs of the lots the applied proposal added (shown as 추가됨). */
  applied_lots?: string[];
}
interface ApplyResult {
  already_applied: boolean;
  batch_id: string;
  removed?: string[];
  added_lots?: string[];
  added_buildings?: string[];
  held?: { pnu: string; reasons: string[] }[];
}

export const VERDICT_TEXT: Record<Verdict, string> = {
  CONSISTENT: "모든 자료 일치",
  FILE_ONLY: "파일에만 있음 (파일 오류 의심)",
  API_ONLY: "대장에만 있음 (누락 의심)",
  SOURCE_CONFLICT: "자료끼리 다름",
  CHECK_FAILED: "확인 못 함 (조회 실패)",
};
const CHECK_TEXT: Record<string, string> = {
  land: "토지대장",
  cadastre: "연속지적도",
  address: "주소 API",
  building: "건축물대장",
  import: "가져온 파일",
};
const STATUS_TEXT: Record<Status, string> = {
  OK: "일치",
  MISMATCH: "불일치",
  NOT_FOUND: "없음",
  EXPECTED_NONE: "없음(정상)",
  NOT_CHECKED: "확인 못 함",
};
const ORDER: Verdict[] = ["FILE_ONLY", "API_ONLY", "SOURCE_CONFLICT", "CHECK_FAILED"];
const KEY = ["parcel-verification"] as const;

function apiMessage(e: unknown): string {
  if (e instanceof ApiError && e.status === 409) {
    const code = (e.body as { detail?: { code?: string } } | null)?.detail?.code;
    if (code === "proposal_hash_mismatch") return "제안이 바뀌었습니다. 검증을 다시 실행하세요.";
    return "구역 동기화나 다른 작업이 진행 중입니다. 끝난 뒤 다시 시도하세요.";
  }
  if (e instanceof ApiError && e.status === 503) return "건축물대장 조회에 실패해 아무것도 바꾸지 않았습니다. 나중에 다시 시도하세요.";
  return errorMessage(e);
}

/**
 * 편입 필지 교차 검증 (docs/22): 토지대장·연속지적도·주소 API·건축물대장과 가져온 파일을 대조한 결과.
 * 검증은 읽기 전용이고, 수정 적용은 별도 버튼 + 확인 창(백업 확인, 제거·추가 목록 전부 표시)으로만 한다.
 * ADMIN / SUPER_ADMIN only.
 */
export function ParcelVerification({ districtId }: { districtId: string }) {
  const qc = useQueryClient();
  const { user } = useSession();
  const allowed = hasRole(user, "ADMIN", "SUPER_ADMIN");
  const latest = useQuery({
    queryKey: [...KEY, districtId],
    enabled: allowed,
    queryFn: async () => {
      try {
        return await apiFetch<VerifyRun>(`/api/admin/parcel-verification/districts/${encodeURIComponent(districtId)}/latest`);
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      }
    },
  });
  const [busy, setBusy] = useState<"run" | "apply" | "rollback" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ticked, setTicked] = useState<string[]>([]);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [backupOk, setBackupOk] = useState(false);
  const [applied, setApplied] = useState<ApplyResult | null>(null);
  if (!allowed) return null;

  const run = latest.data ?? null;
  const refresh = () => void qc.invalidateQueries({ queryKey: [...KEY, districtId] });

  async function startRun() {
    setBusy("run");
    setError(null);
    setApplied(null);
    try {
      const r = await apiFetch<VerifyRun>(`/api/admin/parcel-verification/districts/${encodeURIComponent(districtId)}/run`, { method: "POST" });
      qc.setQueryData([...KEY, districtId], r);
      setTicked([]);
    } catch (e) {
      setError(apiMessage(e));
    } finally {
      setBusy(null);
    }
  }

  async function apply() {
    if (!run?.proposal_hash) return;
    setBusy("apply");
    setError(null);
    try {
      const r = await apiFetch<ApplyResult>(`/api/admin/parcel-verification/runs/${encodeURIComponent(run.run_id)}/apply`, {
        method: "POST",
        body: { proposal_hash: run.proposal_hash, add_lots: ticked, backup_confirmed: backupOk },
      });
      setApplied(r);
      setConfirmOpen(false);
      refresh();
    } catch (e) {
      setError(apiMessage(e));
    } finally {
      setBusy(null);
    }
  }

  async function rollback(batchId: string) {
    setBusy("rollback");
    setError(null);
    try {
      await apiFetch(`/api/admin/parcel-verification/batches/${encodeURIComponent(batchId)}/rollback`, { method: "POST" });
      setApplied(null);
      refresh();
    } catch (e) {
      setError(apiMessage(e));
    } finally {
      setBusy(null);
    }
  }

  const p = run?.proposal;
  const changes = p ? p.remove.length + p.add_buildings.length + ticked.length : 0;
  const issues = run ? [...run.issues].sort((a, b) => ORDER.indexOf(a.verdict) - ORDER.indexOf(b.verdict) || a.pnu.localeCompare(b.pnu)) : [];
  const unavailable = run ? Object.entries(run.summary.sources).filter(([, s]) => !s.available || s.disabled) : [];

  return (
    <section aria-labelledby="pverify-h" className="space-y-3 rounded-md border border-border bg-surface p-4 text-sm">
      <h3 id="pverify-h" className="font-semibold">
        편입 필지 교차 검증 (토지대장 · 연속지적도 · 주소 API · 건축물대장)
      </h3>
      <p className="text-muted-foreground">
        가져온 편입 필지 목록을 공공 자료와 하나씩 대조합니다. 파일도, API도 맞다고 가정하지 않습니다. 검증은 데이터를 바꾸지 않으며, 조회에 실패한 항목은 &apos;확인 못
        함&apos;으로 남깁니다(일치로 보지 않음). 필지당 여러 번 조회하므로 몇 분 걸립니다.
      </p>
      <div className="flex flex-wrap gap-2">
        <Button type="button" variant="outline" size="sm" disabled={busy !== null} onClick={startRun}>
          {busy === "run" ? "검증 중… (몇 분 걸립니다)" : "검증 실행 (읽기 전용)"}
        </Button>
        {run && (
          <>
            <a className="inline-flex items-center rounded-md border border-border px-3 py-1 text-xs" href={`/api/admin/parcel-verification/runs/${run.run_id}/csv?scope=issues`}>
              문제 목록 CSV
            </a>
            <a className="inline-flex items-center rounded-md border border-border px-3 py-1 text-xs" href={`/api/admin/parcel-verification/runs/${run.run_id}/csv?scope=all`}>
              전체 CSV
            </a>
          </>
        )}
      </div>
      {error && (
        <p role="alert" className="font-medium text-danger">
          {error}
        </p>
      )}
      {latest.isLoading && <p className="text-muted-foreground">불러오는 중…</p>}
      {latest.isSuccess && !run && <p className="text-muted-foreground">아직 검증 기록이 없습니다.</p>}

      {run && (
        <div data-testid="pverify-report" className="space-y-3">
          <p>
            {new Date(run.created_at).toLocaleString("ko-KR")} 검증 · 필지 {formatNumber(run.targets)} · 외부 조회 {formatNumber(run.summary.external_calls_total)}회 ·
            상태 {run.status === "ok" ? "완료" : run.status === "partial" ? "일부 확인 못 함" : run.status}
          </p>
          {unavailable.length > 0 && (
            <ul className="list-disc pl-5 text-consent-pending-text">
              {unavailable.map(([name, s]) => (
                <li key={name}>
                  {name}: {s.disabled ? "조회 중 중단됨" : "연결 없음"} — 이 자료로는 확인하지 못했습니다.
                </li>
              ))}
            </ul>
          )}
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-5">
            {(["CONSISTENT", ...ORDER] as Verdict[]).map((v) => (
              <div key={v}>
                <dt className="text-xs text-muted-foreground">{VERDICT_TEXT[v]}</dt>
                <dd className="tabular-nums font-semibold" data-testid={`verdict-${v}`}>
                  {formatNumber(run.summary.verdicts[v] ?? 0)}
                </dd>
              </div>
            ))}
          </dl>
          <table className="w-full text-xs">
            <caption className="sr-only">자료별 대조 결과</caption>
            <thead>
              <tr className="text-left text-muted-foreground">
                <th scope="col">자료</th>
                {(Object.keys(STATUS_TEXT) as Status[]).map((s) => (
                  <th key={s} scope="col" className="text-right">
                    {STATUS_TEXT[s]}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {Object.entries(run.summary.checks).map(([c, counts]) => (
                <tr key={c}>
                  <th scope="row" className="text-left font-normal">
                    {CHECK_TEXT[c] ?? c}
                  </th>
                  {(Object.keys(STATUS_TEXT) as Status[]).map((s) => (
                    <td key={s} className="text-right tabular-nums">
                      {formatNumber(counts[s] ?? 0)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>

          {(issues.length > 0 || run.api_only.length > 0) && (
            <div className="space-y-1">
              <h4 className="font-semibold">확인이 필요한 항목 (구청 자료와 대조하세요)</h4>
              <ul className="space-y-1" data-testid="pverify-issues">
                {issues
                  .filter((r) => r.verdict === "FILE_ONLY")
                  .map((r) => (
                    <IssueRow key={r.pnu} r={r} />
                  ))}
                {run.api_only.map((a) => (
                  <li key={`${a.kind}-${a.pnu}-${a.register_id}`}>
                    <span className="font-medium">[{VERDICT_TEXT.API_ONLY}]</span> {a.jibun ?? a.pnu} ({a.pnu}):{" "}
                    {a.kind === "building" ? `대장 건물 ${a.register_id}이(가) DB에 없음` : `건물 ${a.register_id}의 부속지번인데 편입 목록에 없음`}
                  </li>
                ))}
                {issues
                  .filter((r) => r.verdict !== "FILE_ONLY")
                  .map((r) => (
                    <IssueRow key={r.pnu} r={r} />
                  ))}
              </ul>
            </div>
          )}

          {p && (
            <div className="space-y-2 rounded-md border border-border p-3">
              <h4 className="font-semibold">수정 제안</h4>
              <p className="text-xs text-muted-foreground">
                제거는 토지대장과 연속지적도 둘 다에서 두 번 조회해도 없고, 소유·동의·건물 자료가 없는 필지만입니다(목록에서 빼기만 하고 필지 기록은 남깁니다). 자료가 있는 필지는
                &apos;보류&apos;로 두고 사람이 판단합니다. 편입 목록 밖의 지번 추가는 구역 범위를 바꾸므로 체크한 것만 반영합니다.
              </p>
              <ProposalList title="목록에서 제거" items={p.remove.map((x) => `${x.jibun} (${x.pnu})`)} />
              <ProposalList title="보류 — 사람이 판단" items={p.hold.map((x) => `${x.jibun} (${x.pnu}): ${x.reasons.join(", ")}`)} />
              <ProposalList title="건물 추가 (건축물대장, 편입 필지 위)" items={p.add_buildings.map((x) => `${x.register_id} — ${x.jibun ?? x.pnu}`)} />
              {p.add_lots.length > 0 && (
                <fieldset className="space-y-1">
                  <legend className="text-xs font-medium">편입 목록 밖 지번 추가 (선택, 기본 해제)</legend>
                  {p.add_lots.map((x) => {
                    const added = (run.applied_lots ?? []).includes(x.pnu);
                    return (
                      <label key={x.pnu} className="flex items-center gap-2 text-xs">
                        <input
                          type="checkbox"
                          checked={added || ticked.includes(x.pnu)}
                          disabled={added || run.applied_batch_id !== null}
                          onChange={(e) => setTicked(e.target.checked ? [...ticked, x.pnu] : ticked.filter((t) => t !== x.pnu))}
                        />
                        {x.jibun} ({x.pnu}) — 건물 {x.register_ids.join(", ")}의 부속지번
                        {added && (
                          <span data-testid={`pverify-added-${x.pnu}`} className="rounded bg-muted px-1.5 py-0.5 font-semibold">
                            추가됨
                          </span>
                        )}
                        {!added && run.applied_batch_id !== null && <span className="text-muted-foreground">(추가하지 않음)</span>}
                      </label>
                    );
                  })}
                </fieldset>
              )}
              {run.applied_batch_id ? (
                <div className="flex flex-wrap items-center gap-2">
                  <p className="text-xs">이 제안은 이미 적용되었습니다.</p>
                  <Button type="button" variant="outline" size="sm" disabled={busy !== null} onClick={() => rollback(run.applied_batch_id!)}>
                    {busy === "rollback" ? "되돌리는 중…" : "적용 되돌리기"}
                  </Button>
                </div>
              ) : (
                <Button type="button" size="sm" disabled={busy !== null || changes === 0} onClick={() => setConfirmOpen(true)}>
                  수정 적용…
                </Button>
              )}
              {applied && (
                <p role="status" data-testid="pverify-applied">
                  적용했습니다: 제거 {applied.removed?.length ?? 0} · 건물 추가 {applied.added_buildings?.length ?? 0} · 지번 추가 {applied.added_lots?.length ?? 0} · 보류{" "}
                  {applied.held?.length ?? 0}
                </p>
              )}
            </div>
          )}
        </div>
      )}

      {p && (
        <Dialog open={confirmOpen} onOpenChange={(o) => !o && setConfirmOpen(false)}>
          <DialogContent className="max-h-[85vh] max-w-xl overflow-y-auto">
            <DialogHeader>
              <DialogTitle>수정 적용 확인</DialogTitle>
              <DialogDescription>아래 항목이 한 번에 반영됩니다. 적용 뒤에도 &apos;적용 되돌리기&apos;로 원래대로 돌릴 수 있습니다.</DialogDescription>
            </DialogHeader>
            <div className="space-y-2 text-sm" data-testid="pverify-confirm">
              <ProposalList title="목록에서 제거" items={p.remove.map((x) => `${x.jibun} (${x.pnu})`)} />
              <ProposalList title="건물 추가" items={p.add_buildings.map((x) => `${x.register_id} — ${x.jibun ?? x.pnu}`)} />
              <ProposalList title="편입 목록에 지번 추가" items={p.add_lots.filter((x) => ticked.includes(x.pnu)).map((x) => `${x.jibun} (${x.pnu})`)} />
              <p className="text-consent-pending-text">
                적용 전에 데이터베이스 백업을 받으세요 (서버에서 <code>scripts/backup.sh</code>).
              </p>
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={backupOk} onChange={(e) => setBackupOk(e.target.checked)} />
                백업을 받았습니다
              </label>
              <div className="flex justify-end gap-2">
                <Button type="button" variant="outline" size="sm" onClick={() => setConfirmOpen(false)}>
                  취소
                </Button>
                <Button type="button" size="sm" disabled={!backupOk || busy !== null} onClick={apply}>
                  {busy === "apply" ? "적용 중…" : "적용"}
                </Button>
              </div>
            </div>
          </DialogContent>
        </Dialog>
      )}
    </section>
  );
}

function IssueRow({ r }: { r: VerifyIssue }) {
  const bad = Object.entries(r.checks).filter(([, c]) => c.status === "MISMATCH" || c.status === "NOT_FOUND" || c.status === "NOT_CHECKED");
  return (
    <li>
      <span className="font-medium">[{VERDICT_TEXT[r.verdict]}]</span> {r.jibun} ({r.pnu}):{" "}
      {bad.map(([k, c]) => `${CHECK_TEXT[k] ?? k} ${STATUS_TEXT[c.status]}${c.reason ? `(${c.reason})` : ""}`).join(" · ")}
      {r.hints && r.hints.length > 0 && <> · 다른 지번 후보: {r.hints.map((h) => `${h.alt_lot} (${h.kind === "mountain_flag" ? "산 구분" : "본번·부번 뒤바뀜"})`).join(", ")}</>}
      {r.note && <span className="block text-xs text-muted-foreground">{r.note}</span>}
    </li>
  );
}

function ProposalList({ title, items }: { title: string; items: string[] }) {
  return (
    <div>
      <p className="text-xs font-medium">
        {title} ({formatNumber(items.length)})
      </p>
      {items.length > 0 && (
        <ul className="list-disc pl-5 text-xs">
          {items.map((t) => (
            <li key={t}>{t}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
