import type { Config } from "tailwindcss";
import base from "../tailwind.config";

// the main app's theme; content = only what the public page can render (relative to this file)
const config: Config = {
  ...base,
  content: { relative: true, files: ["./app/**/*.{ts,tsx}", "../components/**/*.{ts,tsx}", "../lib/**/*.{ts,tsx}"] },
};

export default config;
