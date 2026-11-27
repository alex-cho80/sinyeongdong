"use client";

import { useState } from "react";
import { FormError, TextField } from "@/components/admin/form-bits";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { apiFetch } from "@/lib/api";
import { adminErrorMessage } from "@/lib/assets";
import { OWNER_PATH } from "@/lib/people";

/**
 * (G) 이름 확정 for a provisional owner: rename in place and clear is_provisional. The owner id stays,
 * so the voter unit (voter_id) and its consent record are kept — nothing has to be re-entered.
 */
export function ConfirmOwnerNameDialog({
  ownerId,
  currentName,
  onClose,
  onDone,
}: {
  ownerId: string;
  currentName: string;
  onClose: () => void;
  onDone: (name: string) => void;
}) {
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) return setError("소유자 이름을 입력하세요.");
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`${OWNER_PATH}/owners/${ownerId}`, { method: "PUT", body: { display_name: name.trim(), is_provisional: false } });
      onDone(name.trim());
    } catch (err) {
      setError(adminErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>이름 확정</DialogTitle>
          <DialogDescription>
            임시 소유자 &ldquo;{currentName}&rdquo;의 이름을 명부의 이름으로 바꿉니다. 같은 소유자로 유지되므로 입력한 동의는 그대로 남습니다. 소유 정보 검증은 소유자
            관리에서 따로 합니다.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-3" noValidate>
          <TextField label="소유자 이름 (필수)" value={name} onChange={setName} maxLength={200} autoComplete="off" />
          {error && <FormError>{error}</FormError>}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={onClose}>
              취소
            </Button>
            <Button type="submit" disabled={busy}>
              {busy ? "저장 중…" : "이름 확정"}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
