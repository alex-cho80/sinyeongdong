import { PublicDashboard } from "@/components/public/PublicDashboard";

/**
 * The GitHub Pages page (static export only, docs/21): the same public dashboard, reading the
 * published snapshot file instead of /api.
 */
export default function PagesHome() {
  return <PublicDashboard source="static" />;
}
