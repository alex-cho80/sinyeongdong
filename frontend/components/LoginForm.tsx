"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { MfaEnroll } from "@/components/MfaEnroll";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { errorMessage } from "@/lib/errors";
import { useEnroll, useLogin, useVerifyMfa, type EnrollResult } from "@/lib/session";

type Step = { kind: "password" } | { kind: "mfa"; enroll: EnrollResult | null };

export function LoginForm() {
  const router = useRouter();
  const [step, setStep] = useState<Step>({ kind: "password" });
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);

  const login = useLogin();
  const enroll = useEnroll();
  const verify = useVerifyMfa();
  const busy = login.isPending || enroll.isPending || verify.isPending;

  async function submitPassword(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      const res = await login.mutateAsync({ email: email.trim(), password });
      setPassword(""); // do not keep the password around once the first factor passed
      if (res.enrollment_required) {
        const enrollment = await enroll.mutateAsync();
        setStep({ kind: "mfa", enroll: enrollment });
      } else {
        setStep({ kind: "mfa", enroll: null });
      }
    } catch (err) {
      setError(errorMessage(err));
    }
  }

  async function submitCode(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await verify.mutateAsync(code);
      router.push("/admin");
    } catch (err) {
      setCode("");
      setError(errorMessage(err));
    }
  }

  const errorBox = (
    <div aria-live="assertive" className="min-h-0">
      {error && (
        <p role="alert" className="rounded-md border border-danger bg-consent-disagree-soft px-3 py-2 text-sm font-medium text-consent-disagree-text">
          {error}
        </p>
      )}
    </div>
  );

  if (step.kind === "password") {
    return (
      <form onSubmit={submitPassword} className="space-y-4" noValidate>
        <div className="space-y-2">
          <Label htmlFor="email">이메일</Label>
          <Input id="email" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
        </div>
        <div className="space-y-2">
          <Label htmlFor="password">비밀번호</Label>
          <Input
            id="password"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </div>
        {errorBox}
        <Button type="submit" className="w-full" disabled={busy || !email || !password}>
          {busy ? "확인 중…" : "로그인"}
        </Button>
      </form>
    );
  }

  return (
    <form onSubmit={submitCode} className="space-y-4" noValidate>
      {step.enroll ? (
        <MfaEnroll secret={step.enroll.secret} otpauthUri={step.enroll.otpauth_uri} />
      ) : (
        <p className="text-sm text-muted-foreground">인증 앱에 표시된 6자리 코드를 입력하세요.</p>
      )}
      <div className="space-y-2">
        <Label htmlFor="code">인증 코드 (6자리)</Label>
        <Input
          id="code"
          inputMode="numeric"
          autoComplete="one-time-code"
          maxLength={6}
          pattern="[0-9]{6}"
          autoFocus
          required
          className="text-center font-mono text-lg tracking-[0.5em]"
          value={code}
          onChange={(e) => setCode(e.target.value.replace(/\D/g, ""))}
        />
      </div>
      {errorBox}
      <Button type="submit" className="w-full" disabled={busy || code.length !== 6}>
        {verify.isPending ? "확인 중…" : "확인"}
      </Button>
      <Button
        type="button"
        variant="ghost"
        className="w-full"
        onClick={() => {
          setStep({ kind: "password" });
          setCode("");
          setError(null);
        }}
      >
        처음으로 돌아가기
      </Button>
    </form>
  );
}
