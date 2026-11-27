import {
  BarChart3,
  Building2,
  ClipboardCheck,
  Database,
  FileCheck2,
  ContactRound,
  Home,
  LayoutDashboard,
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
  // (P) one menu, three tabs: 공동주택 호 / 단독·건물 / 토지만 (/admin/units?tab=units|buildings|land)
  { href: "/admin/units", label: "세대·건물 소유자/동의", icon: ContactRound, roles: ALL },
  { href: "/admin/owners", label: "소유자 관리", icon: UserSquare, roles: ALL },
  { href: "/admin/consents", label: "동의 대상자 관리", icon: Users, roles: ALL },
  { href: "/admin/consent-documents", label: "동의서 관리", icon: FileCheck2, roles: ALL },
  { href: "/admin/reports", label: "통계 및 보고서", icon: BarChart3, roles: ALL },
  // read-only view of connections for everyone; API key entry inside is SUPER_ADMIN (backend-enforced)
  { href: "/admin/public-data", label: "공공데이터 연계", icon: ShieldCheck, roles: ALL },
  // data-gap review: readable by every role (backend READ), so every role sees the entry
  { href: "/admin/validation", label: "데이터 검증", icon: ClipboardCheck, roles: ALL },
  { href: "/admin/settings", label: "시스템 설정", icon: Settings, roles: ["SUPER_ADMIN"] },
];

export function navItemsFor(role: Role | null | undefined): NavItem[] {
  return NAV_ITEMS.filter((i) => !!role && i.roles.includes(role));
}

export function isActive(pathname: string | null, href: string): boolean {
  if (!pathname) return false;
  return href === "/admin" ? pathname === "/admin" : pathname === href || pathname.startsWith(`${href}/`);
}
