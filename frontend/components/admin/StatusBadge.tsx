import { CircleAlert, CircleCheck, CircleDashed, CircleX, type LucideIcon } from "lucide-react";
import { cn } from "@/lib/utils";

export type BadgeKind = "CONNECTED" | "NONE" | "ERROR" | "SECURED" | "MISSING";

const BADGES: Record<BadgeKind, { text: string; cls: string; Icon: LucideIcon }> = {
  CONNECTED: { text: "연결됨", cls: "bg-consent-agree-soft text-consent-agree-text", Icon: CircleCheck },
  SECURED: { text: "확보됨", cls: "bg-consent-agree-soft text-consent-agree-text", Icon: CircleCheck },
  NONE: { text: "미연결", cls: "bg-consent-unknown-soft text-consent-unknown-text", Icon: CircleDashed },
  MISSING: { text: "미확보", cls: "bg-consent-unknown-soft text-consent-unknown-text", Icon: CircleAlert },
  ERROR: { text: "오류", cls: "bg-consent-disagree-soft text-consent-disagree-text", Icon: CircleX },
};

/** Status is always conveyed by the text (and icon shape), never by colour alone. */
export function StatusBadge({ kind, testId, className }: { kind: BadgeKind; testId?: string; className?: string }) {
  const { text, cls, Icon } = BADGES[kind];
  return (
    <span
      data-testid={testId}
      className={cn("inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold", cls, className)}
    >
      <Icon aria-hidden="true" className="h-3.5 w-3.5" />
      {text}
    </span>
  );
}
