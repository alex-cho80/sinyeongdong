"use client";

import * as DialogPrimitive from "@radix-ui/react-dialog";
import { ChevronDown, KeyRound, LogOut, Menu, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { toast } from "sonner";
import { AdminNav } from "@/components/AdminNav";
import { ChangePasswordDialog } from "@/components/ChangePasswordDialog";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { LOGIN_PATH } from "@/lib/api";
import { ROLE_LABELS, useLogout, type SessionUser } from "@/lib/session";

const APP_NAME = "신영동 동의현황 관리";

/** Authenticated layout: fixed sidebar >= 1024px, off-canvas drawer below. */
export function AdminShell({ user, children }: { user: SessionUser; children: ReactNode }) {
  const router = useRouter();
  const logout = useLogout();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [pwOpen, setPwOpen] = useState(false);

  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[16rem_1fr]">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-[60] focus:rounded-md focus:bg-surface focus:px-3 focus:py-2"
      >
        본문으로 건너뛰기
      </a>

      <aside className="hidden border-r border-border bg-surface lg:block">
        <div className="sticky top-0 flex h-screen flex-col">
          <div className="border-b border-border px-5 py-4 text-base font-semibold text-primary">{APP_NAME}</div>
          <div className="flex-1 overflow-y-auto p-3">
            <AdminNav role={user.role} />
          </div>
        </div>
      </aside>

      <div className="flex min-w-0 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-3 border-b border-border bg-surface px-4">
          <div className="flex items-center gap-2">
            <DialogPrimitive.Root open={drawerOpen} onOpenChange={setDrawerOpen}>
              <DialogPrimitive.Trigger asChild>
                <Button variant="ghost" size="icon" className="lg:hidden" aria-label="메뉴 열기">
                  <Menu className="h-5 w-5" aria-hidden="true" />
                </Button>
              </DialogPrimitive.Trigger>
              <DialogPrimitive.Portal>
                <DialogPrimitive.Overlay className="fixed inset-0 z-40 bg-foreground/50 lg:hidden" />
                <DialogPrimitive.Content
                  aria-describedby={undefined}
                  className="fixed inset-y-0 left-0 z-50 flex w-72 max-w-[85vw] flex-col bg-surface shadow-lg lg:hidden"
                >
                  <div className="flex items-center justify-between border-b border-border px-4 py-3">
                    <DialogPrimitive.Title className="text-base font-semibold text-primary">{APP_NAME}</DialogPrimitive.Title>
                    <DialogPrimitive.Close asChild>
                      <Button variant="ghost" size="icon" aria-label="메뉴 닫기">
                        <X className="h-5 w-5" aria-hidden="true" />
                      </Button>
                    </DialogPrimitive.Close>
                  </div>
                  <div className="flex-1 overflow-y-auto p-3">
                    <AdminNav role={user.role} onNavigate={() => setDrawerOpen(false)} />
                  </div>
                </DialogPrimitive.Content>
              </DialogPrimitive.Portal>
            </DialogPrimitive.Root>
            <span className="text-sm font-semibold text-primary lg:hidden">{APP_NAME}</span>
          </div>

          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" className="h-10 gap-2 px-2" aria-label={`계정 메뉴: ${user.email}, ${ROLE_LABELS[user.role]}`}>
                <span className="hidden text-right leading-tight sm:block">
                  <span className="block text-sm font-medium">{user.email}</span>
                  <span className="block text-xs text-muted-foreground">{ROLE_LABELS[user.role]}</span>
                </span>
                <span className="sm:hidden text-sm">계정</span>
                <ChevronDown className="h-4 w-4" aria-hidden="true" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuLabel>
                {user.email} · {ROLE_LABELS[user.role]}
              </DropdownMenuLabel>
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => setPwOpen(true)}>
                <KeyRound className="h-4 w-4" aria-hidden="true" />
                비밀번호 변경
              </DropdownMenuItem>
              <DropdownMenuItem
                onSelect={() =>
                  logout.mutate(undefined, {
                    onSuccess: () => router.replace(LOGIN_PATH),
                    // the server session may still be alive: stay here and say so
                    onError: () => toast.error("로그아웃하지 못했습니다. 네트워크를 확인한 뒤 다시 시도하세요. (아직 로그인된 상태입니다)"),
                  })
                }
              >
                <LogOut className="h-4 w-4" aria-hidden="true" />
                로그아웃
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </header>

        <main id="main" tabIndex={-1} className="flex-1 p-4 sm:p-6">
          {children}
        </main>
      </div>

      <ChangePasswordDialog open={pwOpen} onOpenChange={setPwOpen} />
    </div>
  );
}
