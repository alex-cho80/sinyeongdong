import { redirect } from "next/navigation";

/** (P) the old 단독·건물 page is a tab of 세대·건물 소유자/동의 now: keep its links working. */
export default async function Page({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const sp = await searchParams;
  const tab = sp.tab === "land" || sp.tab === "parcels" ? "land" : "buildings";
  const q = new URLSearchParams();
  q.set("tab", tab);
  for (const [k, v] of Object.entries(sp)) if (k !== "tab" && typeof v === "string") q.set(k, v);
  redirect(`/admin/units?${q.toString()}`);
}
