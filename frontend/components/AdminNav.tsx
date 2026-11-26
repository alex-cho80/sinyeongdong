"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { isActive, navItemsFor } from "@/lib/nav";
import type { Role } from "@/lib/session";
import { cn } from "@/lib/utils";

/**
 * Role-filtered sidebar menu. Filtering is presentational only; every API route
 * is authorised server-side, and direct URL access still hits those checks.
 */
export function AdminNav({ role, onNavigate }: { role: Role | null | undefined; onNavigate?: () => void }) {
  const pathname = usePathname();
  return (
    <nav aria-label="주 메뉴">
      <ul className="flex flex-col gap-1">
        {navItemsFor(role).map(({ href, label, icon: Icon }) => {
          const active = isActive(pathname, href);
          return (
            <li key={href}>
              <Link
                href={href}
                onClick={onNavigate}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "flex items-center gap-3 rounded-md px-3 py-2.5 text-sm font-medium transition-colors",
                  active ? "bg-primary text-primary-foreground" : "text-foreground hover:bg-muted",
                )}
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{label}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
