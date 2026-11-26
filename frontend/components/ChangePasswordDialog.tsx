"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError, LOGIN_PATH } from "@/lib/api";
import { errorMessage } from "@/lib/errors";
import { useChangePassword, useLogout, type SessionUser } from "@/lib/session";

const MIN_LENGTH = 12;

/** The change-password form, used by the account-menu dialog and the forced screen. */
function ChangePasswordForm({ onDone, idPrefix }: { onDone: () => void; idPrefix: string }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const change = useChangePassword();

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (next.length < MIN_LENGTH) return setError(`새 비밀번호는 ${MIN_LENGTH}자 이상이어야 합니다.`);
    if (next !== confirm) return setError("새 비밀번호 확인이 일치하지 않습니다.");
    if (next === current) return setError("새 비밀번호는 현재 비밀번호와 달라야 합니다.");
    try {
      await change.mutateAsync({ current_password: current, new_password: next });
      toast.success("비밀번호를 변경했습니다. 다른 기기의 로그인은 해제되었습니다.");
      setCurrent("");
      setNext("");
      setConfirm("");
      onDone();
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 401
          ? "현재 비밀번호가 올바르지 않습니다."
          : err instanceof ApiError && err.status === 429
            ? "시도가 너무 많습니다. 잠시 후 다시 시도하세요."
            : errorMessage(err),
      );
    }
  }

  return (
    <form onSubmit={submit} className="space-y-4" noValidate>
      <div className="space-y-2">
        <Label htmlFor={`${idPrefix}-current`}>현재 비밀번호</Label>
        <Input id={`${idPrefix}-current`} type="password" autoComplete="current-password" required value={current} onChange={(e) => setCurrent(e.target.value)} />
      </div>
      <div className="space-y-2">
        <Label htmlFor={`${idPrefix}-new`}>새 비밀번호 ({MIN_LENGTH}자 이상)</Label>
        <Input id={`${idPrefix}-new`} type="password" autoComplete="new-password" required value={next} onChange={(e) => setNext(e.target.value)} />
      </div>
      <div className="space-y-2">
        <Label htmlFor={`${idPrefix}-confirm`}>새 비밀번호 확인</Label>
        <Input id={`${idPrefix}-confirm`} type="password" autoComplete="new-password" required value={confirm} onChange={(e) => setConfirm(e.target.value)} />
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
  );
}

export function ChangePasswordDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>비밀번호 변경</DialogTitle>
          <DialogDescription>변경하면 이 기기를 제외한 다른 로그인 세션이 모두 해제됩니다.</DialogDescription>
        </DialogHeader>
        {open && <ChangePasswordForm idPrefix="cp" onDone={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  );
}

/**
 * Shown right after MFA when the password was chosen by someone else (account created or
 * password reset by a SUPER_ADMIN, or the CLI). Nothing else of the admin area is reachable
 * (the backend answers 403 password_change_required) until the password is changed.
 */
export function ForcedPasswordChange({ user }: { user: SessionUser }) {
  const router = useRouter();
  const logout = useLogout();
  return (
    <main id="main" className="mx-auto flex min-h-screen max-w-md flex-col justify-center gap-4 p-6">
      <h1 className="text-xl font-semibold">비밀번호를 먼저 변경하세요</h1>
      <p className="text-sm text-muted-foreground">
        {user.email} 계정의 비밀번호는 관리자가 정한 초기·재설정 비밀번호입니다. 본인만 아는 새 비밀번호로 바꾼 뒤에 관리 화면을 사용할 수 있습니다.
      </p>
      <ChangePasswordForm idPrefix="fcp" onDone={() => undefined} />
      <Button
        type="button"
        variant="outline"
        onClick={() =>
          logout.mutate(undefined, {
            onSuccess: () => router.replace(LOGIN_PATH),
            onError: () => toast.error("로그아웃하지 못했습니다. 다시 시도하세요. (아직 로그인된 상태입니다)"),
          })
        }
      >
        로그아웃
      </Button>
    </main>
  );
}
