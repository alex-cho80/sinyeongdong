import { PublicDashboard } from "@/components/public/PublicDashboard";
import { staticSummaryUrl } from "@/lib/public";

// inlined at build time by pages-site/next.config.ts (e.g. "/sinyeongdong")
const BASE = process.env.NEXT_PUBLIC_PAGES_BASE_PATH ?? "";

/**
 * The GitHub Pages page (static export only, docs/21): the same public dashboard, reading the
 * published snapshot file instead of /api.
 */
export default function PagesHome() {
  return <PublicDashboard staticUrl={staticSummaryUrl(BASE)} />;
}
