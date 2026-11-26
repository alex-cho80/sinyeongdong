"use client";

import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { useId, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { PAGE_SIZES } from "@/lib/assets";
import { SOURCE_LABELS } from "@/lib/dashboard";
import { formatNumber } from "@/lib/public";
import { cn } from "@/lib/utils";

/** Source of a record. MOCK is always spelled out as 가상 데이터 (text, not colour alone). */
export function SourceBadge({ source }: { source: string }) {
  const mock = source === "MOCK";
  return (
    <span
      data-testid="source-badge"
      className={cn(
        "inline-block rounded-full px-2.5 py-0.5 text-xs font-semibold",
        mock ? "bg-consent-pending-soft text-consent-pending-text" : "bg-muted text-foreground",
      )}
    >
      {SOURCE_LABELS[source] ?? source}
    </span>
  );
}

export const STICKY_TH = "sticky left-0 z-10 bg-muted";
export const STICKY_TD = "sticky left-0 z-10 bg-surface";

export function SortTh({
  column,
  sort,
  onSort,
  children,
  className,
  sticky,
}: {
  column?: string;
  sort: string;
  onSort?: (c: string) => void;
  children: ReactNode;
  className?: string;
  sticky?: boolean;
}) {
  const active = column && (sort === column || sort === `-${column}`);
  const dir = sort === column ? "ascending" : sort === `-${column}` ? "descending" : "none";
  return (
    <th scope="col" aria-sort={column ? dir : undefined} className={cn("px-3 py-2 font-medium", sticky && STICKY_TH, className)}>
      {column && onSort ? (
        <button type="button" onClick={() => onSort(column)} className="inline-flex items-center gap-1 hover:underline">
          {children}
          {!active ? <ArrowUpDown aria-hidden="true" className="h-3.5 w-3.5 opacity-50" /> : dir === "ascending" ? <ArrowUp aria-hidden="true" className="h-3.5 w-3.5" /> : <ArrowDown aria-hidden="true" className="h-3.5 w-3.5" />}
        </button>
      ) : (
        children
      )}
    </th>
  );
}

/** Search box (submit with Enter / 검색) + page size. */
export function ListToolbar({
  label,
  placeholder,
  onSearch,
  pageSize,
  onPageSize,
  children,
}: {
  label: string;
  placeholder?: string;
  onSearch: (q: string) => void;
  pageSize: number;
  onPageSize: (n: number) => void;
  children?: ReactNode;
}) {
  const ids = useId();
  const [text, setText] = useState("");
  return (
    <div className="flex flex-wrap items-end gap-3">
      <form
        role="search"
        className="flex items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          onSearch(text);
        }}
      >
        <div className="space-y-1">
          <Label htmlFor={`${ids}-q`}>{label}</Label>
          <Input id={`${ids}-q`} type="search" value={text} placeholder={placeholder} maxLength={200} onChange={(e) => setText(e.target.value)} className="w-64" />
        </div>
        <Button type="submit" variant="outline">
          검색
        </Button>
      </form>
      <div className="space-y-1">
        <Label htmlFor={`${ids}-ps`}>표시 개수</Label>
        <select
          id={`${ids}-ps`}
          value={pageSize}
          onChange={(e) => onPageSize(Number(e.target.value))}
          className="h-10 rounded-md border border-input bg-surface px-3 text-sm"
        >
          {PAGE_SIZES.map((n) => (
            <option key={n} value={n}>
              {n}개씩
            </option>
          ))}
        </select>
      </div>
      {children}
    </div>
  );
}

export function Pager({ page, pageSize, total, onPage }: { page: number; pageSize: number; total: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 text-sm">
      <span data-testid="total">전체 {formatNumber(total)}건</span>
      <div className="flex items-center gap-3">
        <Button type="button" variant="outline" size="sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>
          이전
        </Button>
        <span aria-live="polite">
          {page} / {pages}
        </span>
        <Button type="button" variant="outline" size="sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>
          다음
        </Button>
      </div>
    </div>
  );
}

/** Horizontally scrollable table frame (first column is sticky via STICKY_TH / STICKY_TD). */
export function TableFrame({ children, label }: { children: ReactNode; label: string }) {
  return (
    <div className="overflow-x-auto rounded-md border border-border bg-surface" role="region" aria-label={label} tabIndex={0}>
      {children}
    </div>
  );
}
