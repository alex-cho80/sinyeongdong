import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AdminNav } from "@/components/AdminNav";
import { NAV_ITEMS } from "@/lib/nav";

vi.mock("next/navigation", () => ({ usePathname: () => "/admin" }));

const ALL_LABELS = [
  "종합 대시보드",
  "정비구역 지도",
  "토지 관리",
  "건축물 관리",
  "세대·건물 소유자/동의", // (P) one menu, three tabs
  "소유자 관리",
  "동의 대상자 관리",
  "동의서 관리",
  "통계 및 보고서",
  "공공데이터 연계",
  "데이터 검증",
  "시스템 설정",
];

describe("AdminNav", () => {
  it("defines the 12 menus in order, each under /admin", () => {
    expect(NAV_ITEMS.map((i) => i.label)).toEqual(ALL_LABELS);
    expect(NAV_ITEMS.every((i) => i.href === "/admin" || i.href.startsWith("/admin/"))).toBe(true);
  });

  it("AdminNav shows 시스템 설정 only for SUPER_ADMIN; read pages for every role", () => {
    const { rerender } = render(<AdminNav role="SUPER_ADMIN" />);
    expect(screen.getAllByRole("link")).toHaveLength(12);
    expect(screen.getByRole("link", { name: "시스템 설정" })).toBeInTheDocument();

    rerender(<AdminNav role="ADMIN" />);
    expect(screen.queryByRole("link", { name: "시스템 설정" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "데이터 검증" })).toBeInTheDocument();

    rerender(<AdminNav role="READ_ONLY" />);
    expect(screen.queryByRole("link", { name: "시스템 설정" })).not.toBeInTheDocument();
    // T15C: the validation page is readable by every role, so the entry is shown to every role
    expect(screen.getByRole("link", { name: "데이터 검증" })).toBeInTheDocument();
    rerender(<AdminNav role="CONSENT_REVIEWER" />);
    expect(screen.getByRole("link", { name: "데이터 검증" })).toBeInTheDocument();
    // read screens stay available
    expect(screen.getByRole("link", { name: "종합 대시보드" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "토지 관리" })).toBeInTheDocument();
  });

  it("marks the current page for assistive technology", () => {
    render(<AdminNav role="ADMIN" />);
    expect(screen.getByRole("link", { name: "종합 대시보드" })).toHaveAttribute("aria-current", "page");
  });
});
