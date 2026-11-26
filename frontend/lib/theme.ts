/**
 * Single source of truth for design tokens.
 * - tailwind.config.ts consumes `palette` / `consentColors` (utility classes)
 *   and emits them as CSS variables (--color-*, --consent-*) through a base
 *   plugin, so globals.css never repeats a hex value.
 * - Components that need a raw colour (map layers, charts) import from here.
 */
export const palette = {
  primary: "#1E3A5F",
  primaryForeground: "#FFFFFF",
  background: "#F8FAFC",
  surface: "#FFFFFF",
  foreground: "#1E293B",
  /** secondary text; slate-600 keeps >= 4.5:1 on background and surface */
  muted: "#475569",
  mutedSurface: "#F1F5F9",
  border: "#E2E8F0",
  /** form control outline, darker than `border`. NOTE: #94A3B8 is only ~2.56:1 on white, below the
   *  3:1 non-text minimum, so a control is never identified by its outline alone (visible label +
   *  the `ring` focus outline carry it). Darken to slate-500 (#64748B, 4.76:1) if outlines must carry meaning. */
  input: "#94A3B8",
  ring: "#1E3A5F",
  success: "#16A34A",
  warning: "#D97706",
  danger: "#DC2626",
} as const;

export type ConsentState = "AGREE" | "DISAGREE" | "PENDING" | "UNKNOWN";

/**
 * Consent state colours. `solid` for map fills/chart marks, `soft` + `text`
 * for badges. Always pair colour with the `label` text (colour is never the
 * only carrier of meaning).
 */
export const consentColors: Record<ConsentState, { solid: string; soft: string; text: string; label: string }> = {
  AGREE: { solid: "#16A34A", soft: "#DCFCE7", text: "#14532D", label: "동의" },
  DISAGREE: { solid: "#DC2626", soft: "#FEE2E2", text: "#7F1D1D", label: "미동의" },
  PENDING: { solid: "#D97706", soft: "#FEF3C7", text: "#78350F", label: "보류" },
  UNKNOWN: { solid: "#6B7280", soft: "#F3F4F6", text: "#374151", label: "미확인" },
};

/**
 * Map-only colours that are not consent states. MIXED has no colour on purpose: it is drawn as a
 * stripe pattern (stripeDark on stripeLight) so it can never be mistaken for a single state.
 */
export const mapColors = {
  /** 산정 제외 */
  excluded: "#2563EB",
  /** 연결된 동의 대상 없음 */
  none: "#F8FAFC",
  /** a status value this UI does not know: neutral grey, never a consent colour */
  other: "#CBD5E1",
  parcelOutline: "#334155",
  stripeDark: "#334155",
  stripeLight: "#FFFFFF",
} as const;

export const fontStack =
  "-apple-system, 'Apple SD Gothic Neo', 'Noto Sans KR', 'Malgun Gothic', sans-serif";

const kebab = (s: string) => s.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`);

/** CSS custom properties for :root, derived from the tokens above. */
export function cssVariables(): Record<string, string> {
  const vars: Record<string, string> = {};
  for (const [k, v] of Object.entries(palette)) vars[`--color-${kebab(k)}`] = v;
  for (const [state, c] of Object.entries(consentColors)) {
    const s = state.toLowerCase();
    vars[`--consent-${s}`] = c.solid;
    vars[`--consent-${s}-soft`] = c.soft;
    vars[`--consent-${s}-text`] = c.text;
  }
  return vars;
}
