import { Suspense } from "react";
import { ImportsView } from "@/components/admin/ImportsView";

export const metadata = { title: "가져오기" };

export default function Page() {
  return (
    <Suspense fallback={null}>
      <ImportsView />
    </Suspense>
  );
}
