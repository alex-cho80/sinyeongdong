"use client";

import * as SelectPrimitive from "@radix-ui/react-select";
import { Check, ChevronDown } from "lucide-react";
import { INTENTS, INTENT_LABEL, type Intent } from "@/lib/consents";
import { cn } from "@/lib/utils";

/** Colour dot per state (theme tokens). The Korean label always sits next to it. */
const DOT: Record<Intent, string> = {
  AGREE: "bg-consent-agree",
  DISAGREE: "bg-consent-disagree",
  PENDING: "bg-consent-pending",
  UNKNOWN: "bg-consent-unknown",
};

export function IntentLabel({ intent }: { intent: Intent }) {
  return (
    <span className="inline-flex items-center gap-2">
      <span aria-hidden="true" className={cn("h-2.5 w-2.5 shrink-0 rounded-full", DOT[intent])} />
      <span>{INTENT_LABEL[intent]}</span>
    </span>
  );
}

interface Props {
  value: Intent;
  onChange: (next: Intent) => void;
  disabled?: boolean;
  /** a save for this control is in flight: stays focusable, changes are ignored by the caller */
  busy?: boolean;
  "aria-label": string;
  className?: string;
}

/** Radix Select: arrow keys / typeahead / Enter work out of the box. */
export function IntentSelect({ value, onChange, disabled, busy, className, "aria-label": ariaLabel }: Props) {
  return (
    <SelectPrimitive.Root value={value} onValueChange={(v) => onChange(v as Intent)} disabled={disabled}>
      <SelectPrimitive.Trigger
        aria-label={ariaLabel}
        aria-busy={busy || undefined}
        className={cn(
          "inline-flex h-9 w-full min-w-[7.5rem] max-md:h-11 items-center justify-between gap-2 rounded-md border border-input bg-surface px-2.5 text-sm disabled:cursor-not-allowed disabled:opacity-60 aria-[busy=true]:opacity-70",
          className,
        )}
      >
        <SelectPrimitive.Value>
          <IntentLabel intent={value} />
        </SelectPrimitive.Value>
        <SelectPrimitive.Icon>
          <ChevronDown aria-hidden="true" className="h-4 w-4 text-muted-foreground" />
        </SelectPrimitive.Icon>
      </SelectPrimitive.Trigger>
      <SelectPrimitive.Portal>
        <SelectPrimitive.Content
          position="popper"
          sideOffset={4}
          className="z-50 min-w-[var(--radix-select-trigger-width)] rounded-md border border-border bg-surface p-1 shadow-md"
        >
          <SelectPrimitive.Viewport>
            {INTENTS.map((i) => (
              <SelectPrimitive.Item
                key={i}
                value={i}
                className="relative flex cursor-pointer select-none items-center gap-2 rounded-sm py-2 pl-7 pr-3 text-sm outline-none data-[highlighted]:bg-muted"
              >
                <SelectPrimitive.ItemIndicator className="absolute left-2">
                  <Check aria-hidden="true" className="h-3.5 w-3.5" />
                </SelectPrimitive.ItemIndicator>
                <SelectPrimitive.ItemText>
                  <IntentLabel intent={i} />
                </SelectPrimitive.ItemText>
              </SelectPrimitive.Item>
            ))}
          </SelectPrimitive.Viewport>
        </SelectPrimitive.Content>
      </SelectPrimitive.Portal>
    </SelectPrimitive.Root>
  );
}
