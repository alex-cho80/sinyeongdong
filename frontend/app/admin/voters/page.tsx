import { redirect } from "next/navigation";

// the old placeholder route; 동의 대상자 관리 now lives at /admin/consents
export default function Page() {
  redirect("/admin/consents");
}
