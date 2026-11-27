/**
 * One place that composes 동/호 labels on the frontend (mirror of backend app/services/unit_labels.py).
 * Real 건축HUB 전유부 values already carry the suffix ('다동', '2층302호'); typed/imported values often
 * do not ('가', '302', 'B01'). The suffix is appended only when the trimmed value lacks it, so a label
 * never reads '호호' or '동동'.
 */
export function withSuffix(value: string | null | undefined, suffix: "동" | "호"): string | null {
  const v = (value ?? "").trim();
  if (!v) return null;
  return v.endsWith(suffix) ? v : `${v}${suffix}`;
}

/** '다동' + '2층302호' -> '다동 2층302호'; '가' + '101' -> '가동 101호'; '' when both are empty. */
export function unitPlaceLabel(dong: string | null | undefined, ho: string | null | undefined): string {
  return [withSuffix(dong, "동"), withSuffix(ho, "호")].filter(Boolean).join(" ");
}
