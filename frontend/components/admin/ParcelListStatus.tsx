"use client";

import { useId, useState } from "react";
import { toast } from "sonner";
import { FormError } from "@/components/admin/form-bits";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { PARCEL_LIST_NOTE_MAX, confirmParcelList, parcelListErrorMessage, unconfirmParcelList, type District } from "@/lib/districts";
import { formatDateTime } from "@/lib/public";
import { hasRole, useSession } from "@/lib/session";
import { cn } from "@/lib/utils";

/**
 * 편입 필지 목록: where it came from and whether the 구청 confirmed it. While unconfirmed no
 * official rate is ever produced (backend blocker OFFICIAL_LIST_UNCONFIRMED). Only SUPER_ADMIN
 * records or withdraws the confirmation; everyone else reads.
 */
export function ParcelListStatus({ district, onChanged }: { district: District; onChanged?: () => void }) {
  const { user } = useSession();
  const isSuper = hasRole(user, "SUPER_ADMIN");
  const confirmed = district.parcel_list_status === "CONFIRMED";
  const count = district.parcel_count ?? 0; // tolerate an older backend without the field
  const [open, setOpen] = useState<"confirm" | "unconfirm" | null>(null);
  const [note, setNote] = useState("");
  const [noteError, setNoteError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const noteId = useId();

  const close = () => {
    setOpen(null);
    setNote("");
    setNoteError(null);
    setError(null);
  };

  async function submit() {
    const text = note.trim();
    if (open === "confirm" && !text) return setNoteError("확인 근거(문서번호·일자 등)를 입력하세요.");
    setBusy(true);
    setError(null);
    try {
      if (open === "confirm") await confirmParcelList(district.id, text);
      else await unconfirmParcelList(district.id, text || null);
      toast.success(open === "confirm" ? "구청 확인을 기록했습니다." : "구청 확인을 해제했습니다.");
      close();
      onChanged?.();
    } catch (e) {
      setError(parcelListErrorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div data-testid="parcel-list-status" className="mt-3 space-y-2 rounded-md border border-border p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">편입 필지 목록</span>
        <span
          data-testid="parcel-list-chip"
          className={cn(
            "rounded-full px-2.5 py-0.5 text-xs font-semibold",
            confirmed ? "bg-consent-agree-soft text-consent-agree-text" : "bg-consent-pending-soft text-consent-pending-text",
          )}
        >
          {confirmed ? "구청 확인됨" : "구청 미확인"}
        </span>
        <span className="text-muted-foreground">{count.toLocaleString("ko-KR")}필지</span>
      </div>
      <dl className="grid gap-x-6 gap-y-1 sm:grid-cols-[auto_1fr]">
        <dt className="text-muted-foreground">목록 출처</dt>
        <dd className="whitespace-pre-wrap break-words">{district.parcel_list_source || "미입력"}</dd>
        {confirmed && (
          <>
            <dt className="text-muted-foreground">구청 확인</dt>
            <dd>
              {formatDateTime(district.parcel_list_confirmed_at)}
              {district.parcel_list_confirmed_by_email ? ` · ${district.parcel_list_confirmed_by_email}` : ""}
            </dd>
            <dt className="text-muted-foreground">확인 근거</dt>
            <dd className="whitespace-pre-wrap break-words">{district.parcel_list_confirm_note}</dd>
          </>
        )}
      </dl>
      {count === 0 && <p className="text-xs text-muted-foreground">편입 필지 목록이 아직 없습니다. 목록을 가져온 뒤 확인을 기록할 수 있습니다.</p>}
      {!confirmed && count > 0 && (
        <p className="text-xs font-medium text-consent-pending-text">
          구청 확인 전 편입 필지 목록입니다 — 공식 수치 아님. 확인 전에는 모든 동의율이 잠정으로만 표시됩니다.
        </p>
      )}
      {isSuper ? (
        <div className="flex flex-wrap gap-2">
          {confirmed ? (
            <Button type="button" variant="outline" size="sm" onClick={() => setOpen("unconfirm")}>
              확인 해제
            </Button>
          ) : (
            <Button type="button" size="sm" disabled={count === 0} onClick={() => setOpen("confirm")}>
              구청 확인 표시
            </Button>
          )}
        </div>
      ) : (
        <p className="text-xs text-muted-foreground">구청 확인 표시는 최고관리자만 할 수 있습니다.</p>
      )}

      <Dialog open={open !== null} onOpenChange={(o) => !o && close()}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>{open === "unconfirm" ? "구청 확인 해제" : "구청 확인 표시"}</DialogTitle>
            <DialogDescription>
              {open === "unconfirm"
                ? "확인을 해제하면 다시 확인할 때까지 모든 동의율이 잠정으로 표시됩니다."
                : "구청이 이 편입 필지 목록을 확인한 경우에만 기록하세요. 기록하면 다른 잠정 사유가 없을 때 공식 동의율이 산정됩니다."}
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-1">
            <Label htmlFor={noteId}>{open === "unconfirm" ? "해제 사유 (선택)" : "확인 근거 (필수: 문서번호·일자 등)"}</Label>
            <textarea
              id={noteId}
              value={note}
              maxLength={PARCEL_LIST_NOTE_MAX}
              rows={3}
              aria-invalid={noteError ? true : undefined}
              aria-describedby={noteError ? `${noteId}-err` : undefined}
              onChange={(e) => {
                setNote(e.target.value);
                setNoteError(null);
              }}
              className="w-full rounded-md border border-input bg-surface px-3 py-2 text-sm aria-[invalid=true]:border-danger"
            />
            {noteError && (
              <p id={`${noteId}-err`} role="alert" className="text-xs font-medium text-danger">
                {noteError}
              </p>
            )}
          </div>
          {error && <FormError>{error}</FormError>}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={close}>
              취소
            </Button>
            <Button type="button" variant={open === "unconfirm" ? "destructive" : "default"} disabled={busy} onClick={submit}>
              {busy ? "처리 중…" : open === "unconfirm" ? "확인 해제" : "확인 기록"}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
