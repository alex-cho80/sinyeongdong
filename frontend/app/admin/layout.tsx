"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { AdminShell } from "@/components/AdminShell";
import { ForcedPasswordChange } from "@/components/ChangePasswordDialog";
import { Skeleton } from "@/components/ui/skeleton";
import { LOGIN_PATH } from "@/lib/api";
import { useSession } from "@/lib/session";

/**
 * Client-side guard for UX only (redirects, no flash of admin chrome). Every
 * /api/admin/* and /api/super/* call is authorised again by the backend, so
 * bypassing this layout exposes no data.
 */
export default function AdminLayout({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { user, isLoading } = useSession();
  const onLogin = pathname === LOGIN_PATH;

  useEffect(() => {
    if (isLoading) return;
    if (!user && !onLogin) router.replace(LOGIN_PATH);
    if (user && onLogin) router.replace("/admin");
  }, [isLoading, user, onLogin, router]);

  if (onLogin) return <>{children}</>;

  if (isLoading || !user) {
    return (
      <div className="p-6" role="status" aria-label="확인 중">
        <Skeleton className="h-8 w-48" />
        <span className="sr-only">로그인 상태를 확인하는 중입니다.</span>
      </div>
    );
  }

  // a password someone else chose (new account / reset) must be replaced before anything else;
  // the backend refuses every other admin API call meanwhile (403 password_change_required)
  if (user.mustChangePassword) return <ForcedPasswordChange user={user} />;

  return <AdminShell user={user}>{children}</AdminShell>;
}
