"use client";

import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import { useChangePassword } from "@/lib/session";

const MIN_LENGTH = 12;

export function ChangePasswordDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const change = useChangePassword();

  function reset() {
    setCurrent("");
    setNext("");
    setConfirm("");
    setError(null);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (next.length < MIN_LENGTH) return setError(`새 비밀번호는 ${MIN_LENGTH}자 이상이어야 합니다.`);
    if (next !== confirm) return setError("새 비밀번호 확인이 일치하지 않습니다.");
    if (next === current) return setError("새 비밀번호는 현재 비밀번호와 달라야 합니다.");
    try {
      await change.mutateAsync({ current_password: current, new_password: next });
      toast.success("비밀번호를 변경했습니다. 다른 기기의 로그인은 해제되었습니다.");
      reset();
      onOpenChange(false);
    } catch (err) {
      setError(err instanceof ApiError && err.status === 401 ? "현재 비밀번호가 올바르지 않습니다." : errorMessage(err));
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (!o) reset();
        onOpenChange(o);
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>비밀번호 변경</DialogTitle>
          <DialogDescription>변경하면 이 기기를 제외한 다른 로그인 세션이 모두 해제됩니다.</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-4" noValidate>
          <div className="space-y-2">
            <Label htmlFor="cp-current">현재 비밀번호</Label>
            <Input id="cp-current" type="password" autoComplete="current-password" required value={current} onChange={(e) => setCurrent(e.target.value)} />
          </div>
          <div className="space-y-2">
            <Label htmlFor="cp-new">새 비밀번호 ({MIN_LENGTH}자 이상)</Label>
            <Input id="cp-new" type="password" autoComplete="new-password" required value={next} onChange={(e) => setNext(e.target.value)} />
          </div>
          <div className="space-y-2">
            <Label htmlFor="cp-confirm">새 비밀번호 확인</Label>
            <Input id="cp-confirm" type="password" autoComplete="new-password" required value={confirm} onChange={(e) => setConfirm(e.target.value)} />
          </div>
          <div aria-live="assertive">
            {error && (
              <p role="alert" className="rounded-md border border-danger bg-consent-disagree-soft px-3 py-2 text-sm font-medium text-consent-disagree-text">
                {error}
              </p>
            )}
          </div>
          <Button type="submit" className="w-full" disabled={change.isPending || !current || !next || !confirm}>
            {change.isPending ? "변경 중…" : "변경"}
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}
