import type { Config } from "tailwindcss";
import animate from "tailwindcss-animate";
import plugin from "tailwindcss/plugin";
import { consentColors, cssVariables, fontStack, publicConsent, publicFontStack, publicPalette } from "./lib/theme";

const v = (name: string) => `var(--color-${name})`;

const config: Config = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}", "./lib/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        primary: { DEFAULT: v("primary"), foreground: v("primary-foreground") },
        background: v("background"),
        surface: v("surface"),
        foreground: v("foreground"),
        muted: { DEFAULT: v("muted-surface"), foreground: v("muted") },
        border: v("border"),
        input: v("input"),
        ring: v("ring"),
        success: v("success"),
        warning: v("warning"),
        danger: v("danger"),
        destructive: { DEFAULT: v("danger"), foreground: "#FFFFFF" },
        // public dashboard only
        pub: { ...publicPalette, ...Object.fromEntries(Object.entries(publicConsent).map(([k, c]) => [k, c.fill])) },
        consent: Object.fromEntries(
          Object.keys(consentColors).map((k) => {
            const s = k.toLowerCase();
            return [
              s,
              { DEFAULT: `var(--consent-${s})`, soft: `var(--consent-${s}-soft)`, text: `var(--consent-${s}-text)` },
            ];
          }),
        ),
      },
      fontFamily: { sans: [fontStack], public: [publicFontStack] },
      borderRadius: { lg: "0.5rem", md: "0.375rem", sm: "0.25rem" },
    },
  },
  plugins: [
    animate,
    plugin(({ addBase }) => {
      addBase({ ":root": cssVariables() });
    }),
  ],
};

export default config;
