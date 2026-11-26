import {
  BarChart3,
  Building2,
  ClipboardCheck,
  Database,
  FileCheck2,
  Home,
  LayoutDashboard,
  ListChecks,
  Map,
  Settings,
  ShieldCheck,
  Users,
  UserSquare,
  type LucideIcon,
} from "lucide-react";
import type { Role } from "./session";

export interface NavItem {
  href: string;
  label: string;
  icon: LucideIcon;
  /** Roles that see the entry. Hiding is cosmetic: the backend enforces access per route. */
  roles: readonly Role[];
}

const ALL: readonly Role[] = ["SUPER_ADMIN", "ADMIN", "DATA_ENTRY", "CONSENT_REVIEWER", "READ_ONLY"];

export const NAV_ITEMS: readonly NavItem[] = [
  { href: "/admin", label: "종합 대시보드", icon: LayoutDashboard, roles: ALL },
  { href: "/admin/map", label: "정비구역 지도", icon: Map, roles: ALL },
  { href: "/admin/parcels", label: "토지 관리", icon: Database, roles: ALL },
  { href: "/admin/buildings", label: "건축물 관리", icon: Building2, roles: ALL },
  { href: "/admin/housing", label: "건물 유형 확정", icon: ListChecks, roles: ALL },
  { href: "/admin/units", label: "세대 및 전유부 관리", icon: Home, roles: ALL },
  { href: "/admin/owners", label: "소유자 관리", icon: UserSquare, roles: ALL },
  { href: "/admin/consents", label: "동의 대상자 관리", icon: Users, roles: ALL },
  { href: "/admin/consent-documents", label: "동의서 관리", icon: FileCheck2, roles: ALL },
  { href: "/admin/reports", label: "통계 및 보고서", icon: BarChart3, roles: ALL },
  // read-only view of connections for everyone; API key entry inside is SUPER_ADMIN (backend-enforced)
  { href: "/admin/public-data", label: "공공데이터 연계", icon: ShieldCheck, roles: ALL },
  // import preview / approval workflow: a write workflow, so READ_ONLY and CONSENT_REVIEWER do not get it
  { href: "/admin/validation", label: "데이터 검증", icon: ClipboardCheck, roles: ["SUPER_ADMIN", "ADMIN", "DATA_ENTRY"] },
  { href: "/admin/settings", label: "시스템 설정", icon: Settings, roles: ["SUPER_ADMIN"] },
];

export function navItemsFor(role: Role | null | undefined): NavItem[] {
  return NAV_ITEMS.filter((i) => !!role && i.roles.includes(role));
}

export function isActive(pathname: string | null, href: string): boolean {
  if (!pathname) return false;
  return href === "/admin" ? pathname === "/admin" : pathname === href || pathname.startsWith(`${href}/`);
}
