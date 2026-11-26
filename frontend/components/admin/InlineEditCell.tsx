"use client";

import { useEffect, useId, useRef, useState } from "react";
import { cn } from "@/lib/utils";

interface Props {
  /** e.g. "소유자 A 비고": the input is labelled with it, the edit button with "<label> 편집" */
  label: string;
  value: string | null;
  type?: "text" | "date";
  maxLength?: number;
  disabled?: boolean;
  /** a save of this cell is in flight: the shown value is the typed one, marked 저장 중 */
  saving?: boolean;
  placeholder?: string;
  /** called with the trimmed value (null when emptied); only when it differs from `value` */
  onCommit: (next: string | null) => void;
  className?: string;
}

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

/** Click to edit; Enter or blur commits, Escape cancels. Validation mirrors the backend schema. */
export function InlineEditCell({ label, value, type = "text", maxLength, disabled, saving, placeholder, onCommit, className }: Props) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  const cancelled = useRef(false);
  const refocus = useRef(false);
  const button = useRef<HTMLButtonElement>(null);
  const errId = useId();

  useEffect(() => {
    if (!editing && refocus.current) {
      refocus.current = false;
      button.current?.focus();
    }
  }, [editing]);

  if (disabled) return <span className={className}>{value || "—"}</span>;

  const start = () => {
    cancelled.current = false;
    setDraft(value ?? "");
    setError(null);
    setEditing(true);
  };

  const commit = () => {
    if (cancelled.current) return;
    const next = draft.trim() === "" ? null : draft.trim();
    if (next === (value ?? null)) {
      setEditing(false);
      return;
    }
    if (next !== null) {
      if (type === "date" && !DATE_RE.test(next)) return setError("날짜 형식(YYYY-MM-DD)으로 입력해 주세요.");
      if (maxLength !== undefined && next.length > maxLength) return setError(`${maxLength}자 이하로 입력해 주세요.`);
    }
    cancelled.current = true; // an unmount-time blur must not commit twice
    setEditing(false);
    onCommit(next);
  };

  if (!editing) {
    return (
      <button
        ref={button}
        type="button"
        aria-label={`${label} 편집`}
        onClick={start}
        className={cn("w-full min-w-[5rem] rounded-sm px-1 py-1 text-left hover:bg-muted", className)}
      >
        {value || <span className="text-muted-foreground">—</span>}
        {saving && <span className="ml-1 text-xs text-muted-foreground">(저장 중)</span>}
      </button>
    );
  }

  return (
    <div>
      <input
        autoFocus
        type={type}
        aria-label={label}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? errId : undefined}
        value={draft}
        onChange={(e) => {
          setDraft(e.target.value);
          setError(null);
        }}
        placeholder={placeholder}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            refocus.current = true;
            commit();
          } else if (e.key === "Escape") {
            e.preventDefault();
            cancelled.current = true;
            refocus.current = true;
            setEditing(false);
          }
        }}
        className="h-9 w-full min-w-[8rem] rounded-md border border-input bg-surface px-2 text-sm aria-[invalid=true]:border-danger"
      />
      {error && (
        <p id={errId} role="alert" className="mt-1 text-xs text-danger">
          {error}
        </p>
      )}
    </div>
  );
}
