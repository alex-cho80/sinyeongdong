"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { toast } from "sonner";
import { ConfirmDialog } from "@/components/admin/ConfirmDialog";
import { FormError, SaveStatus, TextField } from "@/components/admin/form-bits";
import { STICKY_TD, TableFrame } from "@/components/admin/list-controls";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import {
  PASSWORD_MAX,
  PASSWORD_MIN,
  USERS_KEY,
  createUser,
  generatePassword,
  resetMfa,
  resetPassword,
  settingsErrorMessage,
  updateUser,
  useUsers,
  type AdminUser,
} from "@/lib/settings";
import { ROLE_LABELS, useSession, type Role } from "@/lib/session";
import { cn } from "@/lib/utils";

const ROLES = Object.keys(ROLE_LABELS) as Role[];
const SESSIONS_END = "이 사용자의 모든 로그인 세션이 즉시 종료됩니다.";
const SELECT = "h-10 rounded-md border border-input bg-surface px-3 text-sm";
const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

/**
 * Initial-password input. The value lives only in this component's state
 * (cleared when the dialog unmounts); it is never logged, stored or put in a URL.
 */
function PasswordInput({ value, onChange, error, disabled, manualLabel }: { value: string; onChange: (v: string) => void; error?: string | null; disabled?: boolean; manualLabel: string }) {
  const id = useId();
  const [mode, setMode] = useState<"generate" | "manual">("generate");
  const [copied, setCopied] = useState("");
  return (
    <fieldset className="space-y-2" disabled={disabled}>
      <legend className="text-sm font-medium">초기 비밀번호 만들기</legend>
      <div className="flex flex-wrap gap-4 text-sm">
        <label className="flex items-center gap-2">
          <input
            type="radio"
            name={`${id}-mode`}
            className="h-4 w-4"
            checked={mode === "generate"}
            onChange={() => {
              setMode("generate");
              onChange("");
            }}
          />
          무작위 생성 (권장)
        </label>
        <label className="flex items-center gap-2">
          <input
            type="radio"
            name={`${id}-mode`}
            className="h-4 w-4"
            checked={mode === "manual"}
            onChange={() => {
              setMode("manual");
              onChange("");
            }}
          />
          직접 입력
        </label>
      </div>
      {mode === "generate" ? (
        <div className="space-y-2">
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              setCopied("");
              onChange(generatePassword());
            }}
          >
            무작위 생성
          </Button>
          {value && (
            <div className="space-y-2 rounded-md border border-consent-pending bg-consent-pending-soft p-3 text-sm text-consent-pending-text">
              <code data-testid="generated-password" className="block select-all break-all rounded bg-surface px-2 py-1 font-mono text-base text-foreground">
                {value}
              </code>
              <p>이 비밀번호는 이 창을 닫으면 다시 볼 수 없습니다. 지금 복사해 사용자에게 안전하게 전달하세요.</p>
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  aria-label="비밀번호 복사"
                  onClick={() => {
                    if (!navigator.clipboard) {
                      setCopied("복사하지 못했습니다. 직접 선택해 복사하세요.");
                      return;
                    }
                    navigator.clipboard.writeText(value).then(
                      () => setCopied("복사했습니다."),
                      () => setCopied("복사하지 못했습니다. 직접 선택해 복사하세요."),
                    );
                  }}
                >
                  복사
                </Button>
                <span role="status" aria-live="polite" className="text-xs">
                  {copied}
                </span>
              </div>
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-1">
          <Label htmlFor={`${id}-pw`}>{manualLabel}</Label>
          <Input
            id={`${id}-pw`}
            type="password"
            autoComplete="new-password"
            data-1p-ignore
            data-lpignore="true"
            data-bwignore
            value={value}
            maxLength={PASSWORD_MAX}
            onChange={(e) => onChange(e.target.value)}
            aria-invalid={error ? true : undefined}
            aria-describedby={`${id}-pw-hint`}
          />
          <p id={`${id}-pw-hint`} className="text-xs text-muted-foreground">
            {PASSWORD_MIN}자 이상. 저장 후에는 다시 볼 수 없습니다.
          </p>
        </div>
      )}
      {error && (
        <p role="alert" className="text-xs font-medium text-danger">
          {error}
        </p>
      )}
    </fieldset>
  );
}

function passwordError(pw: string): string | null {
  if (!pw) return "비밀번호를 만들거나 입력하세요.";
  if (pw.length < PASSWORD_MIN) return `비밀번호는 ${PASSWORD_MIN}자 이상이어야 합니다.`;
  return null;
}

function CreateUserDialog({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient();
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role | "">("");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<Record<string, string | null>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const roleId = useId();

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const next: Record<string, string | null> = {};
    if (!EMAIL_RE.test(email.trim())) next.email = "올바른 이메일 주소를 입력하세요.";
    if (!role) next.role = "역할을 선택하세요.";
    next.password = passwordError(password);
    setErrors(next);
    setFormError(null);
    if (Object.values(next).some(Boolean) || !role) return;
    setBusy(true);
    try {
      // plain call, not useMutation: the mutation cache would keep the password
      await createUser({ email: email.trim(), role, password });
      setDone(true);
      void qc.invalidateQueries({ queryKey: USERS_KEY });
      toast.success("사용자를 만들었습니다.");
    } catch (err) {
      setFormError(settingsErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>사용자 추가</DialogTitle>
          <DialogDescription>새 사용자는 첫 로그인 때 2단계 인증(MFA)을 등록하고, 여기서 정한 초기 비밀번호를 바로 바꿔야 합니다(첫 로그인 시 비밀번호 변경 화면이 강제로 나타납니다).</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} noValidate className="space-y-3">
          <TextField label="이메일" type="email" value={email} onChange={setEmail} error={errors.email} autoComplete="off" maxLength={320} disabled={done} />
          <div className="space-y-1">
            <Label htmlFor={roleId}>역할</Label>
            <select
              id={roleId}
              className={cn(SELECT, "w-full")}
              value={role}
              disabled={done}
              onChange={(e) => setRole(e.target.value as Role)}
              aria-invalid={errors.role ? true : undefined}
            >
              <option value="" disabled>
                역할 선택
              </option>
              {ROLES.map((r) => (
                <option key={r} value={r}>
                  {ROLE_LABELS[r]}
                </option>
              ))}
            </select>
            {errors.role && (
              <p role="alert" className="text-xs font-medium text-danger">
                {errors.role}
              </p>
            )}
          </div>
          <PasswordInput value={password} onChange={setPassword} error={errors.password} disabled={done} manualLabel="초기 비밀번호" />
          {formError && <FormError>{formError}</FormError>}
          {done ? (
            <p role="status" className="rounded-md bg-consent-agree-soft px-3 py-2 text-sm font-medium text-consent-agree-text">
              사용자를 만들었습니다. 비밀번호를 전달한 뒤 창을 닫으세요.
            </p>
          ) : (
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={onClose}>
                취소
              </Button>
              <Button type="submit" disabled={busy}>
                {busy ? "만드는 중…" : "사용자 만들기"}
              </Button>
            </div>
          )}
        </form>
      </DialogContent>
    </Dialog>
  );
}

function ResetPasswordDialog({ target, onClose }: { target: AdminUser; onClose: () => void }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const err = passwordError(password);
    setError(err);
    setFormError(null);
    if (err) return;
    setBusy(true);
    try {
      await resetPassword(target.id, password);
      setDone(true);
      toast.success("비밀번호를 재설정했습니다.");
    } catch (x) {
      setFormError(settingsErrorMessage(x));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>비밀번호 재설정</DialogTitle>
          <DialogDescription>
            {target.email}의 비밀번호를 새로 정합니다. {SESSIONS_END} 사용자는 다음 로그인 직후 이 비밀번호를 자기만 아는 비밀번호로 바꿔야 합니다.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} noValidate className="space-y-3">
          <PasswordInput value={password} onChange={setPassword} error={error} disabled={done} manualLabel="새 비밀번호" />
          {formError && <FormError>{formError}</FormError>}
          {done ? (
            <p role="status" className="rounded-md bg-consent-agree-soft px-3 py-2 text-sm font-medium text-consent-agree-text">
              비밀번호를 재설정했습니다. 새 비밀번호를 전달한 뒤 창을 닫으세요.
            </p>
          ) : (
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={onClose}>
                취소
              </Button>
              <Button type="submit" variant="destructive" disabled={busy}>
                {busy ? "처리 중…" : "비밀번호 재설정 확인"}
              </Button>
            </div>
          )}
        </form>
      </DialogContent>
    </Dialog>
  );
}

type Pending = { kind: "active"; user: AdminUser } | { kind: "mfa"; user: AdminUser };

function UserRow({ u, self, onError, onConfirm, onResetPassword }: { u: AdminUser; self: boolean; onError: (m: string) => void; onConfirm: (p: Pending) => void; onResetPassword: (u: AdminUser) => void }) {
  const qc = useQueryClient();
  const id = useId();
  const [role, setRole] = useState<Role>(u.role);
  const change = useMutation({
    mutationFn: () => updateUser(u.id, { role }),
    onSuccess: (x) => {
      void qc.invalidateQueries({ queryKey: USERS_KEY });
      toast.success(`${x.email}의 역할을 ${ROLE_LABELS[x.role]}(으)로 바꿨습니다.`);
    },
    onError: (e) => {
      setRole(u.role);
      onError(settingsErrorMessage(e));
    },
  });
  return (
    <tr className="border-t border-border align-top">
      <th scope="row" className={cn("px-3 py-2 text-left font-medium", STICKY_TD)}>
        {u.email}
        {self && <span className="ml-2 rounded-full bg-muted px-2 py-0.5 text-xs font-normal">본인 계정</span>}
      </th>
      <td className="px-3 py-2">
        <span className="inline-block rounded-full bg-muted px-2.5 py-0.5 text-xs font-semibold">{ROLE_LABELS[u.role] ?? u.role}</span>
      </td>
      <td className="px-3 py-2">{u.active ? "활성" : "비활성"}</td>
      <td className="px-3 py-2">{u.mfa_enrolled ? "등록됨" : "미등록"}</td>
      <td className="px-3 py-2">
        {self ? (
          <span className="text-xs text-muted-foreground">본인 계정은 여기서 바꿀 수 없습니다.</span>
        ) : (
          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor={`${id}-role`} className="sr-only">
              {u.email} 역할
            </label>
            <select id={`${id}-role`} className={SELECT} value={role} onChange={(e) => setRole(e.target.value as Role)}>
              {ROLES.map((r) => (
                <option key={r} value={r}>
                  {ROLE_LABELS[r]}
                </option>
              ))}
            </select>
            <Button type="button" size="sm" variant="outline" aria-label={`${u.email} 역할 변경`} disabled={role === u.role || change.isPending} onClick={() => change.mutate()}>
              역할 변경
            </Button>
            <Button type="button" size="sm" variant="outline" aria-label={`${u.email} ${u.active ? "비활성화" : "활성화"}`} onClick={() => onConfirm({ kind: "active", user: u })}>
              {u.active ? "비활성화" : "활성화"}
            </Button>
            <Button type="button" size="sm" variant="outline" aria-label={`${u.email} MFA 재설정`} onClick={() => onConfirm({ kind: "mfa", user: u })}>
              MFA 재설정
            </Button>
            <Button type="button" size="sm" variant="outline" aria-label={`${u.email} 비밀번호 재설정`} onClick={() => onResetPassword(u)}>
              비밀번호 재설정
            </Button>
          </div>
        )}
      </td>
    </tr>
  );
}

export function UsersPanel() {
  const qc = useQueryClient();
  const { user: me } = useSession();
  const q = useUsers();
  const [creating, setCreating] = useState(false);
  const [resetting, setResetting] = useState<AdminUser | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [pendingError, setPendingError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState("");

  const act = useMutation({
    mutationFn: (p: Pending) => (p.kind === "active" ? updateUser(p.user.id, { active: !p.user.active }) : resetMfa(p.user.id)),
    onSuccess: (_x, p) => {
      void qc.invalidateQueries({ queryKey: USERS_KEY });
      const msg =
        p.kind === "mfa" ? `${p.user.email}의 MFA를 재설정했습니다. 세션이 모두 종료되었습니다.` : p.user.active ? `${p.user.email}을(를) 비활성화했습니다.` : `${p.user.email}을(를) 활성화했습니다.`;
      setPending(null);
      setStatus(msg);
      toast.success(msg);
    },
    onError: (e) => setPendingError(settingsErrorMessage(e)),
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">역할 변경, 활성/비활성, MFA·비밀번호 재설정은 서버에서 다시 검사합니다. 본인 계정과 마지막 최고관리자는 보호됩니다.</p>
        <Button type="button" onClick={() => setCreating(true)}>
          사용자 추가
        </Button>
      </div>
      <SaveStatus message={status} />
      {error && (
        <div role="alert" className="flex items-start justify-between gap-2 rounded-md bg-consent-disagree-soft px-3 py-2 text-sm font-medium text-consent-disagree-text">
          <span>{error}</span>
          <Button type="button" variant="ghost" size="sm" onClick={() => setError(null)}>
            알림 닫기
          </Button>
        </div>
      )}
      {q.isLoading ? (
        <Skeleton className="h-40 w-full" />
      ) : q.error ? (
        <p role="alert" className="text-sm font-medium text-danger">
          {settingsErrorMessage(q.error)}
        </p>
      ) : (
        <TableFrame label="사용자 표">
          <table aria-label="사용자 목록" className="w-full min-w-[56rem] text-left text-sm">
            <thead className="bg-muted text-xs">
              <tr>
                <th scope="col" className="sticky left-0 z-10 bg-muted px-3 py-2 font-medium">
                  이메일
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  역할
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  활성
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  MFA 등록
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  관리
                </th>
              </tr>
            </thead>
            <tbody>
              {q.data?.items.map((u) => (
                <UserRow
                  key={`${u.id}-${u.role}`}
                  u={u}
                  self={!!me && me.email === u.email}
                  onError={setError}
                  onConfirm={(p) => {
                    setPendingError(null);
                    setPending(p);
                  }}
                  onResetPassword={setResetting}
                />
              ))}
            </tbody>
          </table>
        </TableFrame>
      )}

      {creating && <CreateUserDialog onClose={() => setCreating(false)} />}
      {resetting && <ResetPasswordDialog key={resetting.id} target={resetting} onClose={() => setResetting(null)} />}

      <ConfirmDialog
        open={pending !== null}
        title={pending?.kind === "mfa" ? "MFA를 재설정할까요?" : pending?.user.active ? "사용자를 비활성화할까요?" : "사용자를 활성화할까요?"}
        confirmLabel={pending?.kind === "mfa" ? "MFA 재설정 확인" : pending?.user.active ? "비활성화 확인" : "활성화 확인"}
        destructive={pending?.kind === "mfa" || !!pending?.user.active}
        busy={act.isPending}
        error={pendingError}
        onClose={() => setPending(null)}
        onConfirm={() => pending && act.mutate(pending)}
      >
        {pending?.kind === "mfa" ? (
          <p>
            {pending.user.email}의 MFA를 재설정하면 이 사용자는 다음 로그인 때 2단계 인증을 다시 등록해야 합니다. {SESSIONS_END} 다음 로그인에서 비밀번호를 아는 사람이 새 인증 앱을 등록하게 되므로(최초 등록 신뢰), 계정 탈취가 의심되면 비밀번호도 함께 재설정하세요.
          </p>
        ) : pending?.user.active ? (
          <p>
            {pending.user.email}을(를) 비활성화하면 로그인할 수 없고, {SESSIONS_END.replace("이 사용자의 ", "")}
          </p>
        ) : (
          <p>{pending?.user.email}이(가) 다시 로그인할 수 있게 됩니다.</p>
        )}
      </ConfirmDialog>
    </div>
  );
}
