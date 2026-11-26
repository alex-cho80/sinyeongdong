import { redirect } from "next/navigation";

/** Old location of 건물 유형 확정; it now lives under 건축물 관리. */
export default function Page() {
  redirect("/admin/buildings/housing");
}
