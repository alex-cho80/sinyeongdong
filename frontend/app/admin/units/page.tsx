import { Suspense } from "react";
import { OwnersConsentView } from "@/components/admin/OwnersConsentView";

export const metadata = { title: "세대·건물 소유자/동의" };

export default function Page() {
  return (
    <Suspense>
      <OwnersConsentView />
    </Suspense>
  );
}
