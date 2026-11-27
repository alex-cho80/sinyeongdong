"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { apiFetch } from "@/lib/api";
import { invalidateAssets } from "@/lib/assets";
import { invalidateAfterPeopleChange } from "@/lib/people";
import {
  CONFLICT_REASONS,
  MAX_UPLOAD_BYTES,
  PREVIEW_TTL_DAYS,
  importErrorMessage,
  rollbackConflicts,
  type ImportBatch,
  type RollbackConflict,
} from "@/lib/imports";
import { formatNumber } from "@/lib/public";
import { postRosterDecisions } from "@/lib/roster";
import { hasRole, useSession } from "@/lib/session";
import { RosterReview } from "@/components/admin/RosterReview";

interface Props {
  /** backend import kind, e.g. "district_parcels" */
  kind: string;
  /** shown in headings: what is being imported */
  label: string;
  /** column names for the optional header mapping (value = backend name; label shown) */
  columns?: (string | { value: string; label: string })[];
  /** extra multipart fields, e.g. { district_id } */
  extraFields?: Record<string, string>;
  /** called after an approve or rollback changed data, so the caller can refresh */
  onDone?: () => void;
  /** 편입 필지 목록 only: the list's 출처 (sent as parcel_list_source) */
  sourceField?: boolean;
}

type Phase = { name: "idle" } | { name: "preview"; batch: ImportBatch } | { name: "approved"; batch: ImportBatch } | { name: "rolled_back"; batch: ImportBatch };

/** rows the approved batch applied (what a rollback will undo) */
const batchApplied = (p: Phase): number => {
  if (p.name === "idle") return 0;
  const a = p.batch.summary?.applied?.applied;
  return typeof a === "number" ? a : 0;
};

const n = (v: unknown) => formatNumber(typeof v === "number" ? v : 0);

const isRosterChanged = (e: unknown) => {
  const d = (e as { status?: number; body?: { detail?: { message?: string } } }).body?.detail;
  return (e as { status?: number }).status === 409 && typeof d === "object" && d?.message === "roster_changed";
};

/**
 * Reusable upload -> preview -> approve / discard -> rollback flow for every import kind.
 * Only batch summaries are shown; the file content is never logged or kept (only the File handle
 * lives in state until the preview is created).
 */
export function ImportWizard({ kind, label, columns = [], extraFields, onDone, sourceField = false }: Props) {
  const ids = useId();
  const qc = useQueryClient();
  const { user } = useSession();
  const canUpload = hasRole(user, "SUPER_ADMIN", "ADMIN", "DATA_ENTRY");
  const canApprove = hasRole(user, "SUPER_ADMIN", "ADMIN");
  const roster = kind === "owner_roster";

  const [phase, setPhase] = useState<Phase>({ name: "idle" });
  const [file, setFile] = useState<File | null>(null);
  const [mapping, setMapping] = useState<{ header: string; column: string }[]>([]);
  const [listSource, setListSource] = useState("");
  const [skipErrors, setSkipErrors] = useState(false);
  const [busy, setBusy] = useState<"upload" | "approve" | "discard" | "rollback" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [conflicts, setConflicts] = useState<{ count: number; items: RollbackConflict[] } | null>(null);
  const [confirm, setConfirm] = useState<"rollback" | "discard" | null>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLInputElement>(null);

  const reset = () => {
    setPhase({ name: "idle" });
    setFile(null);
    setMapping([]);
    setSkipErrors(false);
    setError(null);
    setConflicts(null);
    if (input.current) input.current.value = "";
  };

  /** approve and rollback make the server rebuild voter units and recalculate, whatever the kind */
  function refreshSummaries() {
    invalidateAssets(qc);
    invalidateAfterPeopleChange(qc);
  }

  async function upload() {
    if (!file) return setError("파일을 선택하세요.");
    if (!/\.(xlsx|csv)$/i.test(file.name)) return setError("엑셀(.xlsx) 또는 CSV(.csv) 파일만 올릴 수 있습니다.");
    if (file.size > MAX_UPLOAD_BYTES) return setError("파일이 너무 큽니다. 최대 5 MB까지 올릴 수 있습니다.");
    setError(null);
    setBusy("upload");
    try {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("kind", kind);
      for (const [k, v] of Object.entries(extraFields ?? {})) fd.append(k, v);
      if (sourceField && listSource.trim()) fd.append("parcel_list_source", listSource.trim());
      const map = Object.fromEntries(mapping.filter((m) => m.header.trim() && m.column).map((m) => [m.header.trim(), m.column]));
      if (Object.keys(map).length > 0) fd.append("column_map", JSON.stringify(map));
      const batch = await apiFetch<ImportBatch>("/api/admin/imports", { method: "POST", body: fd });
      setSkipErrors(false);
      setPhase({ name: "preview", batch });
    } catch (e) {
      setError(importErrorMessage(e));
    } finally {
      setBusy(null);
    }
  }

  async function approve(batch: ImportBatch, skip = skipErrors) {
    setBusy("approve");
    setError(null);
    try {
      const done = await apiFetch<ImportBatch>(`/api/admin/imports/${batch.id}/approve`, { method: "POST", body: { skip_error_rows: skip } });
      setPhase({ name: "approved", batch: done });
      toast.success("가져오기를 승인했습니다.");
      refreshSummaries();
      onDone?.();
    } catch (e) {
      setError(importErrorMessage(e));
      if (roster && isRosterChanged(e)) {
        // the data changed since the preview: re-plan so the user sees (and confirms) the new plan
        try {
          setPhase({ name: "preview", batch: await postRosterDecisions(batch.id, {}) });
        } catch {
          /* the message above already tells the user what to do */
        }
      }
    } finally {
      setBusy(null);
    }
  }

  async function discard(batch: ImportBatch) {
    setBusy("discard");
    setError(null);
    try {
      await apiFetch(`/api/admin/imports/${batch.id}/discard`, { method: "POST" });
      toast.success("미리보기를 폐기했습니다.");
      reset();
    } catch (e) {
      setError(importErrorMessage(e));
    } finally {
      setBusy(null);
    }
  }

  async function rollback(batch: ImportBatch, force: boolean) {
    setBusy("rollback");
    setError(null);
    try {
      const done = await apiFetch<ImportBatch & { rollback?: { removed: number; conflict_count: number; forced: boolean } }>(
        `/api/admin/imports/${batch.id}/rollback`,
        { method: "POST", body: { force_partial: force } },
      );
      setConflicts(null);
      const summary = { ...(done.summary as NonNullable<ImportBatch["summary"]>), rollback: done.rollback ?? done.summary?.rollback };
      setPhase({ name: "rolled_back", batch: { ...done, summary } });
      toast.success("가져오기를 되돌렸습니다.");
      refreshSummaries();
      onDone?.();
    } catch (e) {
      const c = rollbackConflicts(e);
      if (c) setConflicts(c);
      else {
        setConflicts(null);
        setError(importErrorMessage(e));
      }
    } finally {
      setBusy(null);
    }
  }

  if (user && !canUpload) {
    return <p className="text-sm text-muted-foreground">업로드 권한이 없습니다. 관리자 또는 자료 입력 담당자에게 요청하세요.</p>;
  }

  const batch = phase.name === "idle" ? null : phase.batch;
  const s = batch?.summary;
  const applied = (s?.applied ?? {}) as Record<string, number | string | undefined>;

  return (
    <div className="space-y-4">
      <p className="text-xs text-muted-foreground">
        파일은 .xlsx 또는 .csv, 최대 5 MB입니다. 미리보기 데이터는 {PREVIEW_TTL_DAYS}일 후 삭제됩니다. 승인하거나 폐기하기 전까지는 서버에 업로드한 내용(개인정보가 포함될 수 있음)이 보관됩니다.
      </p>

      {phase.name === "idle" && (
        <div className="space-y-3">
          <div className="space-y-1.5">
            <Label htmlFor={`${ids}-file`}>파일 선택 (.xlsx 또는 .csv)</Label>
            <Input
              id={`${ids}-file`}
              ref={input}
              type="file"
              accept=".xlsx,.csv,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
              onChange={(e) => {
                setFile(e.target.files?.[0] ?? null);
                setError(null);
              }}
            />
          </div>

          {sourceField && (
            <div className="space-y-1.5">
              <Label htmlFor={`${ids}-source`}>목록 출처 (필수)</Label>
              <Input
                id={`${ids}-source`}
                value={listSource}
                maxLength={500}
                aria-describedby={`${ids}-source-hint`}
                placeholder="예: 네이버 지적도 + 토지대장 API로 자체 작성(구청 미확인)"
                onChange={(e) => setListSource(e.target.value)}
              />
              <p id={`${ids}-source-hint`} className="text-xs text-muted-foreground">
                이 목록을 어디서 받았거나 어떻게 만들었는지 적습니다(예: 구청 공문 번호, 자체 작성). 비워 두면 파일의 &apos;출처&apos; 열 값을 씁니다. 둘 다 없으면
                미리보기를 만들 수 없습니다.
              </p>
            </div>
          )}

          {columns.length > 0 && (
            <div className="space-y-2">
              <Button type="button" variant="outline" size="sm" onClick={() => setMapping((m) => [...m, { header: "", column: "" }])}>
                열 이름 매핑 추가
              </Button>
              <p className="text-xs text-muted-foreground">파일의 머리글이 시스템 열 이름과 다를 때만 사용하세요.</p>
              {mapping.map((m, i) => (
                <div key={i} className="flex flex-wrap items-center gap-2">
                  <Input
                    aria-label={`파일의 열 이름 ${i + 1}`}
                    className="w-48"
                    value={m.header}
                    maxLength={100}
                    onChange={(e) => setMapping((all) => all.map((x, j) => (j === i ? { ...x, header: e.target.value } : x)))}
                  />
                  <span aria-hidden="true">→</span>
                  <select
                    aria-label={`시스템 열 ${i + 1}`}
                    value={m.column}
                    onChange={(e) => setMapping((all) => all.map((x, j) => (j === i ? { ...x, column: e.target.value } : x)))}
                    className="h-10 rounded-md border border-input bg-surface px-3 text-sm"
                  >
                    <option value="">선택</option>
                    {columns.map((c) => {
                      const o = typeof c === "string" ? { value: c, label: c } : c;
                      return (
                        <option key={o.value} value={o.value}>
                          {o.label}
                        </option>
                      );
                    })}
                  </select>
                  <Button type="button" variant="ghost" size="sm" aria-label={`매핑 ${i + 1} 삭제`} onClick={() => setMapping((all) => all.filter((_, j) => j !== i))}>
                    삭제
                  </Button>
                </div>
              ))}
            </div>
          )}

          <Button type="button" onClick={upload} disabled={busy !== null}>
            {busy === "upload" ? "올리는 중…" : "미리보기 만들기"}
          </Button>
        </div>
      )}

      {error && (
        <p role="alert" className="text-sm font-medium text-danger">
          {error}
        </p>
      )}

      {batch && s && phase.name === "preview" && roster && (
        <RosterReview
          batch={batch}
          canApprove={canApprove}
          busy={busy !== null}
          onBatch={(b) => setPhase({ name: "preview", batch: b })}
          onApprove={() => void approve(batch, true)}
          onDiscard={() => setConfirm("discard")}
        />
      )}

      {batch && s && phase.name === "preview" && !roster && (
        <div className="space-y-3">
          <h4 className="text-sm font-semibold">{label} 미리보기: {batch.filename}</h4>
          <ul data-testid="import-summary" className="grid grid-cols-2 gap-2 sm:grid-cols-5">
            {[
              ["전체 행", s.rows],
              ["유효", s.valid],
              ["오류 행", s.error_rows],
              ["중복", s.duplicates],
              ["충돌", s.conflicts],
            ].map(([k, v]) => (
              <li key={String(k)} className="rounded-md border border-border bg-surface px-3 py-2 text-sm">
                {k} <strong className="tabular-nums">{n(v)}</strong>
              </li>
            ))}
          </ul>
          {s.ignored_columns && s.ignored_columns.length > 0 && (
            <p className="text-xs text-muted-foreground">무시된 열: {s.ignored_columns.join(", ")}</p>
          )}
          {s.parcel_list_source && (
            <div className="space-y-1 text-sm">
              <p data-testid="import-list-source">
                목록 출처: {s.parcel_list_source} ({s.parcel_list_source_from === "file" ? "파일의 출처 열" : "직접 입력"})
              </p>
              <p className="text-xs font-medium text-consent-pending-text">
                승인하면 목록이 &apos;구청 미확인&apos; 상태가 됩니다(기존 구청 확인 기록은 해제). 구청 확인 전에는 공식 동의율이 산정되지 않습니다.
              </p>
            </div>
          )}

          {s.errors.length > 0 && (
            <div className="space-y-1">
              <p className="text-sm font-medium">
                오류 목록 (처음 {s.errors.length}건){s.errors_truncated ? " — 전체는 오류 CSV로 받으세요" : ""}
              </p>
              <div className="max-h-72 overflow-auto rounded-md border border-border">
                <table aria-label="오류 목록" className="w-full text-left text-sm">
                  <thead className="sticky top-0 bg-muted text-xs">
                    <tr>
                      <th scope="col" className="px-2 py-1.5">행</th>
                      <th scope="col" className="px-2 py-1.5">항목</th>
                      <th scope="col" className="px-2 py-1.5">내용</th>
                    </tr>
                  </thead>
                  <tbody>
                    {s.errors.map((e, i) => (
                      <tr key={i} className="border-t border-border bg-consent-disagree-soft/40">
                        <td className="px-2 py-1 tabular-nums">{e.row}</td>
                        <td className="px-2 py-1">{e.field}</td>
                        <td className="px-2 py-1">{e.message}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
          {s.error_rows > 0 && (
            <a href={`/api/admin/imports/${batch.id}/errors.csv`} download className="inline-block text-sm font-medium text-primary underline-offset-4 hover:underline">
              오류 CSV 받기
            </a>
          )}

          {canApprove ? (
            <div className="space-y-2">
              {s.error_rows > 0 && (
                <label className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={skipErrors} onChange={(e) => setSkipErrors(e.target.checked)} className="h-4 w-4" />
                  오류 행 제외하고 승인
                </label>
              )}
              <div className="flex flex-wrap gap-2">
                <Button type="button" disabled={busy !== null || (s.error_rows > 0 && !skipErrors)} onClick={() => approve(batch)}>
                  승인
                </Button>
                <Button type="button" variant="outline" disabled={busy !== null} onClick={() => setConfirm("discard")}>
                  폐기
                </Button>
              </div>
              {s.error_rows > 0 && !skipErrors && <p className="text-xs text-muted-foreground">오류 행이 있어 승인할 수 없습니다. 파일을 고쳐 다시 올리거나 '오류 행 제외하고 승인'을 선택하세요.</p>}
            </div>
          ) : (
            <div className="space-y-2">
              <p className="text-sm text-muted-foreground">관리자만 승인할 수 있습니다. 관리자가 미리보기를 승인하거나, 아래에서 폐기할 수 있습니다.</p>
              <Button type="button" variant="outline" disabled={busy !== null} onClick={() => setConfirm("discard")}>
                폐기
              </Button>
            </div>
          )}
        </div>
      )}

      {phase.name === "approved" && s && (
        <div className="space-y-3">
          <div data-testid="import-result" role="status" aria-live="polite" className="rounded-md border border-consent-agree bg-consent-agree-soft px-3 py-2 text-sm text-consent-agree-text">
            승인되었습니다. 적용 {n(s.applied?.applied)} · 중복 건너뜀 {n(s.applied?.skipped_duplicates)} · 오류 행 건너뜀 {n(s.applied?.skipped_error_rows)}
            {typeof s.applied?.created_parcel_stubs === "number" && ` · 새 필지 등록 ${n(s.applied.created_parcel_stubs)}`}
          </div>
          {roster && (
            <p data-testid="roster-applied" className="text-sm">
              임시 소유자 이름 확정 {n(applied.renamed_provisional)}명(동의 기록 유지) · 새 소유자 {n(applied.new_owners)}명 · 기존 소유자 사용 {n(applied.existing_owners)}명 · 새
              소유 정보 {n(applied.ownerships_created)}건(대지권 {n(applied.land_shares_added)}건 포함) · 동의 반영 {n(applied.consents_applied)}명 · 확인 필요로 건너뜀{" "}
              {n(applied.skipped_review)}행
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            {canApprove && (
              <Button type="button" variant="outline" disabled={busy !== null} onClick={() => setConfirm("rollback")}>
                되돌리기
              </Button>
            )}
            <Button type="button" variant="ghost" onClick={reset}>
              새 파일 올리기
            </Button>
          </div>
        </div>
      )}

      {phase.name === "rolled_back" && (
        <div className="space-y-3">
          <div data-testid="import-result" role="status" aria-live="polite" className="rounded-md border border-border bg-muted px-3 py-2 text-sm">
            되돌렸습니다. 제거 {n(s?.rollback?.removed)}건
            {s?.rollback?.forced ? ` · 충돌 ${n(s.rollback.conflict_count)}건은 그대로 남겼습니다` : ""}
          </div>
          <Button type="button" variant="ghost" onClick={reset}>
            새 파일 올리기
          </Button>
        </div>
      )}

      <Dialog open={confirm !== null} onOpenChange={(o) => !o && setConfirm(null)}>
        <DialogContent
          role="alertdialog"
          className="max-w-lg"
          onOpenAutoFocus={(e) => {
            e.preventDefault();
            cancelRef.current?.focus(); // the safe choice is the default
          }}
        >
          <DialogHeader>
            <DialogTitle>{confirm === "discard" ? "미리보기를 폐기할까요?" : "가져오기를 되돌릴까요?"}</DialogTitle>
            <DialogDescription>
              {confirm === "discard"
                ? "업로드한 내용이 서버에서 삭제되며 되돌릴 수 없습니다. 다시 하려면 파일을 새로 올려야 합니다."
                : roster
                  ? `${label}: 이름을 확정한 임시 소유자는 원래 임시 이름으로 돌아가고, 새로 만든 소유자·소유 정보는 삭제되며, 바뀐 동의는 가져오기 이전 값으로 복원됩니다.`
                  : `${label}: ${kind === "consents" ? `가져온 ${n(batchApplied(phase))}건을 가져오기 이전 값으로 복원합니다.` : `가져온 ${n(batchApplied(phase))}건을 삭제합니다.`}`}
            </DialogDescription>
          </DialogHeader>
          {confirm === "rollback" && kind === "district_parcels" && (
            <p className="rounded-md bg-consent-pending-soft px-3 py-2 text-sm text-consent-pending-text">
              공식 편입 필지 목록이 삭제되어, 다시 가져오기 전까지 구역 동기화를 실행할 수 없습니다.
            </p>
          )}
          <div className="flex flex-wrap justify-end gap-2">
            <Button ref={cancelRef} type="button" variant="outline" onClick={() => setConfirm(null)}>
              취소
            </Button>
            <Button
              type="button"
              variant="destructive"
              onClick={() => {
                const what = confirm;
                setConfirm(null);
                if (what === "discard" && phase.name === "preview") void discard(phase.batch);
                if (what === "rollback" && phase.name === "approved") void rollback(phase.batch, false);
              }}
            >
              {confirm === "discard" ? "폐기 확인" : "되돌리기 확인"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>

      <Dialog open={conflicts !== null} onOpenChange={(o) => !o && setConflicts(null)}>
        <DialogContent role="alertdialog" className="max-w-lg">
          <DialogHeader>
            <DialogTitle>되돌리기 충돌 {conflicts ? n(conflicts.count) : 0}건</DialogTitle>
            <DialogDescription>
              가져온 뒤 바뀌었거나 다른 데이터가 쓰고 있는 항목이 {conflicts ? n(conflicts.count) : 0}건 있어 그대로 되돌릴 수 없습니다.{" "}
              {roster
                ? "명부 가져오기는 일부만 되돌릴 수 없습니다. 바뀐 항목을 직접 정리한 뒤 다시 시도하세요."
                : "이 항목들은 남기고 나머지만 되돌릴 수 있습니다."}
            </DialogDescription>
          </DialogHeader>
          <ul className="max-h-60 space-y-1 overflow-auto text-sm">
            {conflicts?.items.map((c, i) => (
              <li key={i} className="rounded border border-border px-2 py-1">
                {c.pnu ?? c.register_id ?? c.id} · {CONFLICT_REASONS[c.reason] ?? "확인이 필요한 항목"}
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="outline" autoFocus onClick={() => setConflicts(null)}>
              취소
            </Button>
            {!roster && (
              <Button type="button" variant="destructive" disabled={busy !== null} onClick={() => phase.name === "approved" && rollback(phase.batch, true)}>
                충돌 항목은 남기고 되돌리기
              </Button>
            )}
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
