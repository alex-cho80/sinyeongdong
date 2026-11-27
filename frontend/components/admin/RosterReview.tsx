"use client";

import { useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { importErrorMessage, type ImportBatch } from "@/lib/imports";
import { formatNumber } from "@/lib/public";
import {
  ACTION_LABEL,
  INTENT_LABEL,
  STATUS_LABEL,
  confirmationText,
  fetchRosterRows,
  postRosterDecisions,
  rosterCounts,
  sameNameText,
  type RosterDecisions,
  type RosterFilter,
  type RosterRow,
} from "@/lib/roster";
import { cn } from "@/lib/utils";

const n = (v: unknown) => formatNumber(typeof v === "number" ? v : 0);
const PAGE = 50;

const STATUS_ORDER = ["MATCHED_UNIT", "MATCHED_BUILDING", "MATCHED_LAND", "AMBIGUOUS", "NOT_FOUND", "OUTSIDE_SCOPE", "ERROR"] as const;

interface Props {
  batch: ImportBatch;
  canApprove: boolean;
  busy: boolean;
  /** the batch after a decision (the server re-plans and returns new counts) */
  onBatch: (b: ImportBatch) => void;
  /** approve with skip_error_rows = true (the confirmation text names the skipped rows) */
  onApprove: () => void;
  onDiscard: () => void;
}

/**
 * (item U) 명부 미리보기: counts per match status, a filterable per-row table with the planned action,
 * per-row choices (asset among candidates, 기존 소유자 사용 / 새 소유자로 등록, 공유자로 추가, 임시 소유자를
 * 이을 사람, 건너뛰기) and an explicit confirmation before approve. Names come masked from the server
 * unless the viewer is ADMIN / SUPER_ADMIN; contact is never returned.
 */
export function RosterReview({ batch, canApprove, busy, onBatch, onApprove, onDiscard }: Props) {
  const c = rosterCounts(batch);
  const [filter, setFilter] = useState<RosterFilter>("all");
  const [page, setPage] = useState(1);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const rows = useQuery({
    queryKey: ["imports", batch.id, "roster-rows", filter, page, c?.sig ?? ""],
    queryFn: () => fetchRosterRows(batch.id, filter, page, PAGE),
  });

  if (!c) return null;
  const s = batch.summary!;
  const skipped = c.review_rows + s.error_rows + s.duplicates;
  const sameName = sameNameText(c);

  async function decide(body: RosterDecisions) {
    setSaving(true);
    setError(null);
    try {
      onBatch(await postRosterDecisions(batch.id, body));
    } catch (e) {
      setError(importErrorMessage(e));
    } finally {
      setSaving(false);
    }
  }

  const tabs: [RosterFilter, string, number][] = [
    ["all", "전체", s.rows],
    ["review", "확인 필요", c.review_rows + s.error_rows + s.duplicates + (c.note_rows ?? 0)],
    ["ok", "OK", c.ok_rows - (c.note_rows ?? 0)],
  ];
  const total = rows.data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE));
  const disabled = busy || saving;

  return (
    <div className="space-y-4">
      <h4 className="text-sm font-semibold">명부 미리보기: {batch.filename}</h4>
      <ul data-testid="roster-status-counts" className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7">
        {STATUS_ORDER.map((k) => (
          <li key={k} className={cn("rounded-md border border-border bg-surface px-3 py-2 text-sm", k !== "ERROR" && !k.startsWith("MATCHED") && (c.statuses[k] ?? 0) > 0 && "border-consent-pending")}>
            {STATUS_LABEL[k]} <strong className="tabular-nums">{n(c.statuses[k])}</strong>
          </li>
        ))}
      </ul>
      <p data-testid="roster-plan" className="text-sm">
        적용 {n(c.ok_rows)}행 · 확인 필요(건너뜀) {n(skipped)}행 · 임시 소유자 이름 확정 {n(c.renamed_provisional)}명 · 새 소유자 {n(c.new_owners)}명 · 기존 소유자 사용{" "}
        {n(c.existing_owners)}명 · 동의 반영 {n(c.consents_to_apply)}명
      </p>
      {c.decisions_required > 0 && (
        <p role="note" className="rounded-md bg-consent-pending-soft px-3 py-2 text-sm text-consent-pending-text">
          같은 이름의 기존 소유자가 있는 이름이 {n(c.decisions_required)}개 있습니다. 행마다 &apos;기존 소유자 사용&apos; 또는 &apos;새 소유자로 등록&apos;을 골라야 승인할 수
          있습니다(자동으로 합치지 않습니다).
        </p>
      )}
      {sameName && (
        <p data-testid="roster-same-name" role="note" className="text-sm text-muted-foreground">
          {sameName} (데이터 검증의 &apos;이름이 같은 소유자&apos; 경고에 나옵니다)
        </p>
      )}
      {c.intent_notes > 0 && (
        <p className="text-sm text-muted-foreground">
          동의 의사 {n(c.intent_notes)}행은 기록된 동의와 다르거나 같은 소유자 안에서 서로 달라 반영하지 않습니다. 동의 화면에서 직접 확인하세요.
        </p>
      )}

      <div role="tablist" aria-label="행 보기" className="flex flex-wrap gap-1 border-b border-border">
        {tabs.map(([k, label, count]) => (
          <button
            key={k}
            role="tab"
            type="button"
            aria-selected={filter === k}
            onClick={() => {
              setFilter(k);
              setPage(1);
            }}
            className={cn("-mb-px border-b-2 px-3 py-1.5 text-sm font-medium", filter === k ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:text-foreground")}
          >
            {label} <span className="tabular-nums">({n(count)})</span>
          </button>
        ))}
      </div>

      {error && (
        <p role="alert" className="text-sm font-medium text-danger">
          {error}
        </p>
      )}
      {rows.isLoading ? (
        <p>불러오는 중…</p>
      ) : rows.isError ? (
        <p role="alert" className="text-danger">
          행 목록을 불러오지 못했습니다.
        </p>
      ) : (rows.data?.items.length ?? 0) === 0 ? (
        <p className="rounded-md border border-border bg-surface p-3 text-sm">해당하는 행이 없습니다.</p>
      ) : (
        <div className="max-h-[32rem] overflow-auto rounded-md border border-border">
          <table aria-label="명부 행 목록" className="w-full min-w-[60rem] text-left text-sm">
            <thead className="sticky top-0 bg-muted text-xs">
              <tr>
                {["행", "소유자", "입력한 위치", "일치 결과", "처리", "확인 사항", "선택"].map((h) => (
                  <th key={h} scope="col" className="px-2 py-1.5 font-medium">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.data!.items.map((r) => (
                <RowView key={r.row} r={r} disabled={disabled} decide={decide} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {pages > 1 && (
        <div className="flex items-center gap-2 text-sm">
          <Button type="button" variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
            이전
          </Button>
          <span className="tabular-nums">
            {page} / {pages}
          </span>
          <Button type="button" variant="outline" size="sm" disabled={page >= pages} onClick={() => setPage((p) => p + 1)}>
            다음
          </Button>
        </div>
      )}

      {skipped > 0 && (
        <a href={`/api/admin/imports/${batch.id}/errors.csv`} download className="inline-block text-sm font-medium text-primary underline-offset-4 hover:underline">
          확인 필요·오류 행 CSV 받기
        </a>
      )}

      {canApprove ? (
        <div className="flex flex-wrap gap-2">
          <Button type="button" disabled={disabled || c.decisions_required > 0 || c.ok_rows === 0} onClick={() => setConfirm(true)}>
            승인…
          </Button>
          <Button type="button" variant="outline" disabled={disabled} onClick={onDiscard}>
            폐기
          </Button>
        </div>
      ) : (
        <div className="space-y-2">
          <p className="text-sm text-muted-foreground">관리자만 승인할 수 있습니다. 선택은 저장되어 관리자가 같은 미리보기에서 승인합니다.</p>
          <Button type="button" variant="outline" disabled={disabled} onClick={onDiscard}>
            폐기
          </Button>
        </div>
      )}

      <Dialog open={confirm} onOpenChange={(o) => !o && setConfirm(false)}>
        <DialogContent
          role="alertdialog"
          className="max-w-lg"
          onOpenAutoFocus={(e) => {
            e.preventDefault();
            cancelRef.current?.focus();
          }}
        >
          <DialogHeader>
            <DialogTitle>명부를 반영할까요?</DialogTitle>
            <DialogDescription data-testid="roster-confirm-text">{confirmationText(c)}</DialogDescription>
          </DialogHeader>
          <ul className="list-disc space-y-1 pl-5 text-sm">
            <li>새 소유 정보 {n(c.ownerships_new)}건 · 동의 반영 {n(c.consents_to_apply)}명</li>
            {skipped > 0 && <li>확인 필요·오류 {n(skipped)}행은 건너뜁니다.</li>}
            {sameName && <li>{sameName}</li>}
            <li>한 번에 반영되며, &apos;되돌리기&apos;로 이 가져오기 전 상태로 되돌릴 수 있습니다.</li>
          </ul>
          <div className="flex flex-wrap justify-end gap-2">
            <Button ref={cancelRef} type="button" variant="outline" onClick={() => setConfirm(false)}>
              취소
            </Button>
            <Button
              type="button"
              onClick={() => {
                setConfirm(false);
                onApprove();
              }}
            >
              승인 확인
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function RowView({ r, disabled, decide }: { r: RosterRow; disabled: boolean; decide: (b: RosterDecisions) => void }) {
  const codes = new Set(r.review.map((x) => x.code));
  const place = [r.input.jibun, r.input.building, r.input.dong && `${r.input.dong}`, r.input.ho].filter(Boolean).join(" · ");
  const status = r.status ?? "ERROR";
  const attention = r.action === "SKIP" || r.errors.length > 0 || r.notes.length > 0 || status === "DUPLICATE";
  return (
    <tr className={cn("border-t border-border align-top", attention && "bg-consent-pending-soft/40")} data-testid={`roster-row-${r.row}`}>
      <td className="px-2 py-1.5 tabular-nums">{r.row}</td>
      <td className="px-2 py-1.5">
        {r.name ?? "—"}
        {r.kind_label && r.kind_label !== "개인" && <span className="ml-1 text-xs text-muted-foreground">({r.kind_label})</span>}
        {r.intent && <div className="text-xs text-muted-foreground">동의 의사: {INTENT_LABEL[r.intent] ?? r.intent}</div>}
      </td>
      <td className="px-2 py-1.5">{place || "—"}</td>
      <td className="px-2 py-1.5">
        <span className="font-medium">{STATUS_LABEL[status as keyof typeof STATUS_LABEL] ?? status}</span>
        {r.asset && <div className="text-xs text-muted-foreground">{r.asset.label}</div>}
      </td>
      <td className="px-2 py-1.5">
        {r.action ? ACTION_LABEL[r.action] : "—"}
        {r.action === "RENAME" && r.provisional_name && <div className="text-xs text-muted-foreground">{r.provisional_name} → 명부 이름 (동의 기록 유지)</div>}
      </td>
      <td className="px-2 py-1.5 text-xs">
        <ul className="space-y-0.5">
          {r.errors.map((e, i) => (
            <li key={`e${i}`} className="text-danger">
              {e.field}: {e.message}
            </li>
          ))}
          {r.review.map((x) => (
            <li key={x.code}>{x.message}</li>
          ))}
          {r.notes.map((x) => (
            <li key={x.code} className="text-muted-foreground">
              {x.message}
            </li>
          ))}
        </ul>
      </td>
      <td className="space-y-1 px-2 py-1.5">
        {codes.has("AMBIGUOUS") && (
          <select
            aria-label={`${r.row}행 자산 선택`}
            disabled={disabled}
            defaultValue=""
            onChange={(e) => e.target.value && decide({ rows: { [r.row]: { asset: e.target.value } } })}
            className="h-9 w-full rounded-md border border-input bg-surface px-2 text-sm"
          >
            <option value="">후보 {r.candidate_count}개 중 선택</option>
            {r.candidates.map((cand) => (
              <option key={cand.key} value={cand.key}>
                {cand.label}
                {cand.in_scope === false ? " (편입 필지 밖)" : ""}
              </option>
            ))}
          </select>
        )}
        {r.existing.length > 0 && r.group && r.action !== "RENAME" && (
          <select
            aria-label={`${r.row}행 소유자 선택`}
            disabled={disabled}
            value={r.decision ?? ""}
            onChange={(e) => decide({ groups: { [r.group!]: e.target.value || null } })}
            className="h-9 w-full rounded-md border border-input bg-surface px-2 text-sm"
          >
            <option value="">같은 사람인가요? 선택</option>
            {r.existing.map((o) => (
              <option key={o.id} value={o.id}>
                기존 소유자 사용: {o.name ?? "이름 없음"}
              </option>
            ))}
            <option value="new">새 소유자로 등록</option>
          </select>
        )}
        {codes.has("OTHER_OWNER") && (
          <Button type="button" size="sm" variant="outline" disabled={disabled} onClick={() => decide({ rows: { [r.row]: { action: "apply" } } })}>
            공유자로 추가
          </Button>
        )}
        {codes.has("CO_OWNED_PROVISIONAL") && (
          <Button type="button" size="sm" variant="outline" disabled={disabled} onClick={() => decide({ rows: { [r.row]: { stand_in: true } } })}>
            이 사람이 임시 소유자
          </Button>
        )}
        {codes.has("USER_SKIP") ? (
          <Button type="button" size="sm" variant="ghost" disabled={disabled} onClick={() => decide({ rows: { [r.row]: null } })}>
            건너뛰기 취소
          </Button>
        ) : (
          r.action &&
          r.action !== "SKIP" && (
            <Button type="button" size="sm" variant="ghost" disabled={disabled} onClick={() => decide({ rows: { [r.row]: { action: "skip" } } })}>
              건너뛰기
            </Button>
          )
        )}
      </td>
    </tr>
  );
}
