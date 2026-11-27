/** (0014) A PUBLIC owner (재산관리청) while the approved policy excludes 국·공유지 소유자 from both rates. */
export function PublicExcludedBadge() {
  return (
    <span
      data-testid="public-excluded-badge"
      title="정책에 따라 국·공유지 소유자는 동의율 산정에서 제외됩니다"
      className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-700 ring-1 ring-inset ring-slate-300"
    >
      산정 제외(공공)
    </span>
  );
}
