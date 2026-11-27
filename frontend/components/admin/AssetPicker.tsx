"use client";

import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAssetSearch, useDebounced, type AssetOption } from "@/lib/assets";

/**
 * Search-as-you-type picker (ARIA combobox): type to search by PNU/지번 (parcels) or 건축물명 /
 * register_id (buildings); ArrowUp/Down move, Enter picks, Escape closes. Once chosen the value is
 * shown as text with a 변경 button.
 */
export function AssetPicker({
  kind,
  label,
  value,
  onChange,
  disabled,
}: {
  kind: "parcels" | "buildings";
  label: string;
  value: AssetOption | null;
  onChange: (v: AssetOption | null) => void;
  disabled?: boolean;
}) {
  const id = useId();
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const q = useDebounced(text.trim());
  const search = useAssetSearch(kind, q, open && !value);
  const options = search.data ?? [];

  const pick = (o: AssetOption) => {
    onChange(o);
    setOpen(false);
    setText("");
  };

  if (value) {
    return (
      <div className="space-y-1">
        <span className="text-sm font-medium">{label}</span>
        <div className="flex flex-wrap items-center gap-2">
          <span data-testid="picked-asset" className="rounded-md border border-border bg-muted px-2.5 py-1.5 text-sm">
            {value.label}
          </span>
          {!disabled && (
            <Button type="button" variant="outline" size="sm" onClick={() => onChange(null)}>
              변경
            </Button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="relative space-y-1">
      <Label htmlFor={id}>{label}</Label>
      <Input
        id={id}
        role="combobox"
        aria-expanded={open}
        aria-controls={`${id}-list`}
        aria-autocomplete="list"
        aria-activedescendant={open && options[active] ? `${id}-o${active}` : undefined}
        autoComplete="off"
        value={text}
        disabled={disabled}
        placeholder={kind === "parcels" ? "PNU 또는 지번(주소)으로 검색" : "건축물명, 대장 번호 또는 지번으로 검색"}
        onFocus={() => setOpen(true)}
        onChange={(e) => {
          setText(e.target.value);
          setOpen(true);
          setActive(0);
        }}
        onBlur={() => setOpen(false)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setOpen(true);
            setActive((a) => Math.min(a + 1, Math.max(options.length - 1, 0)));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setActive((a) => Math.max(a - 1, 0));
          } else if (e.key === "Enter" && open && options[active]) {
            e.preventDefault();
            pick(options[active]!);
          } else if (e.key === "Escape" && open) {
            e.stopPropagation(); // close the list, not the surrounding dialog
            setOpen(false);
          }
        }}
      />
      {open && (
        <ul
          id={`${id}-list`}
          role="listbox"
          aria-label={`${label} 검색 결과`}
          className="absolute z-20 mt-1 max-h-56 w-full overflow-auto rounded-md border border-border bg-surface p-1 shadow-md"
        >
          {search.isLoading ? (
            <li className="px-2 py-1.5 text-sm text-muted-foreground">검색 중…</li>
          ) : options.length === 0 ? (
            <li className="px-2 py-1.5 text-sm text-muted-foreground">검색 결과가 없습니다.</li>
          ) : (
            options.map((o, i) => (
              <li
                key={o.id}
                id={`${id}-o${i}`}
                role="option"
                aria-selected={i === active}
                onMouseDown={(e) => {
                  e.preventDefault(); // keep focus in the input
                  pick(o);
                }}
                className={`cursor-pointer rounded-sm px-2 py-1.5 text-sm ${i === active ? "bg-muted" : ""}`}
              >
                {o.label}
              </li>
            ))
          )}
        </ul>
      )}
    </div>
  );
}
