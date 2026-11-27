"use client";

import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useExplain } from "@/lib/consents";

/** Backend reason codes (engine.rates.explain_unit) -> Korean sentences. Raw codes are never shown. */
export const REASON_TEXT: Record<string, string> = {
  EXCLUDED_WHEREABOUTS_UNKNOWN: "소재불명 소유자가 포함되어 동의율 산정 대상(분모)에서 제외되었습니다.",
  JOINT_BELOW_THRESHOLD: "공유자 일부가 동의했지만 동의한 공유자 비율이 공유자 기준에 아직 미치지 못해 동의로 산정되지 않았습니다.",
  LEGACY_UNIT: "소유자별 입력 이전의 동의 대상입니다(읽기 전용). 소유자 각자의 동의를 다시 입력하세요.",
  DOCUMENT_NOT_VERIFIED: "동의서 검증이 끝나지 않아 공식(잠정) 동의율에는 포함되지 않습니다.",
  INTENT_ONLY: "동의 의사만 확인되어 의사 확인 기준 동의율에는 포함됩니다.",
  INCLUDED: "의사 확인 기준과 공식(잠정) 동의율 모두에 동의로 포함됩니다.",
};

const NOT_AGREE = "동의 상태가 '동의'가 아니므로 동의율에서 동의로 산정되지 않습니다.";

interface Props {
  voterId: string | null;
  ownerName: string;
  onClose: () => void;
}

export function ExplainDialog({ voterId, ownerName, onClose }: Props) {
  const q = useExplain(voterId);
  const reasons = q.data?.reasons ?? [];
  return (
    <Dialog open={voterId !== null} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>산정 근거 — {ownerName}</DialogTitle>
          <DialogDescription>이 동의 대상이 동의율에 어떻게 반영되는지 설명합니다.</DialogDescription>
        </DialogHeader>
        {q.data?.threshold && (q.data.owner_count ?? 1) > 1 && (
          <p className="text-sm">
            공유 대상: {q.data.owner_count}명 중 {q.data.agree_count}명 동의(검증된 동의서 {q.data.verified_agree_count}명), 기준 {q.data.threshold} 이상이면 동의입니다.
          </p>
        )}
        {q.isLoading ? (
          <p>불러오는 중…</p>
        ) : q.isError ? (
          <p className="text-danger">근거를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.</p>
        ) : (
          <ul className="list-disc space-y-2 pl-5 text-sm">
            {q.data && !q.data.active && <li>소유 관계 변경으로 대체된 대상입니다. 새 대상의 동의 상태를 확인해 주세요.</li>}
            {reasons.length === 0 ? (
              <li>{NOT_AGREE}</li>
            ) : (
              reasons.map((code) => <li key={code}>{REASON_TEXT[code] ?? "알 수 없는 사유입니다. 관리자에게 문의해 주세요."}</li>)
            )}
          </ul>
        )}
      </DialogContent>
    </Dialog>
  );
}
