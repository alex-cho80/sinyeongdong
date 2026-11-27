/**
 * (0012) Test helpers: the pre-0012 fixtures described ONE consent per voter unit (flat fields). Since
 * consent is per OWNER, `unitOf` turns such a flat fixture into a single-owner unit row whose one
 * member is that owner (owner_id given), and `putOk` builds the per-owner PUT response.
 */
type Row = Record<string, unknown>;

export function memberOf(flat: Row, ownerId: string, name: string | null = (flat.owner_display_name as string) ?? null): Row {
  return {
    owner_id: ownerId, display_name: name, is_provisional: false, whereabouts_unknown: false, kind: "PRIVATE",
    intent: flat.intent ?? "UNKNOWN", document_submitted: flat.document_submitted ?? false,
    document_verified: flat.document_verified ?? false, confirmed_on: flat.confirmed_on ?? null, agreed_on: flat.agreed_on ?? null,
    method: flat.method ?? null, note: flat.note ?? null, version: flat.version ?? 1, updated_at: flat.updated_at ?? null,
    updated_by: flat.updated_by ?? null,
  };
}

export function unitOf(flat: Row, ownerId: string, population: "BUILDING" | "LAND" = "BUILDING"): Row {
  const agree = flat.intent === "AGREE";
  return {
    voter_id: flat.voter_id, population, jibun: flat.jibun ?? null, building_name: flat.building_name ?? null,
    housing_type: flat.housing_type ?? null, dong: flat.dong ?? null, ho: flat.ho ?? null,
    owner_display_name: flat.owner_display_name ?? null, excluded: flat.excluded ?? false, unit_reasons: flat.unit_reasons ?? [],
    owner_count: 1, active: flat.active ?? true, result: flat.intent ?? "UNKNOWN", agree_count: agree ? 1 : 0,
    verified_agree_count: agree && flat.document_verified ? 1 : 0, official: agree && !!flat.document_verified,
    threshold: "1/1", threshold_num: 1, threshold_den: 1, members: [memberOf(flat, ownerId)],
  };
}

/** The PUT /api/admin/consents/owners/{id} answer for a saved single-owner unit. */
export function putOk(unit: Row, summary: unknown = null): Row {
  const m = (unit.members as Row[])[0]!;
  return { consent: m, units: [unit], summary };
}
