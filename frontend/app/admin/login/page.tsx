import type { Metadata } from "next";
import { LoginForm } from "@/components/LoginForm";
import { Card, CardContent, CardDescription, CardHeader } from "@/components/ui/card";

export const metadata: Metadata = { title: "관리자 로그인" };

export default function LoginPage() {
  return (
    <main id="main" className="flex min-h-screen items-center justify-center p-4">
      <Card className="w-full max-w-md">
        <CardHeader>
          <h1 className="text-lg font-semibold leading-tight text-primary">신영동 동의현황 관리</h1>
          <CardDescription>관리자 로그인 · 비밀번호와 2단계 인증이 필요합니다.</CardDescription>
        </CardHeader>
        <CardContent>
          <LoginForm />
        </CardContent>
      </Card>
    </main>
  );
}
