# Two rates (건물 / 토지) — API contract for the UI (migration 0012)

Status: **stable contract of branch `worktree-agent-a2addec3223dcace4` (Phase 1)**. Rules and rulings:
`docs/09-consent-calculation-rules.md` §0. This page lists only what the screens send and read.
All admin endpoints need a session + CSRF header on writes (unchanged).

## 0. What changed for the UI (summary)

| Stop using | Use instead |
|---|---|
| `PUT /api/admin/consents/{voter_id}` (removed, 404/405) | `PUT /api/admin/consents/owners/{owner_id}` |
| a unit row's `intent`, `document_*`, `version`, `joint_agree_count`, `joint_total_count` | the unit's derived `result` + `members[]` (each member = one owner's own consent, with its own `version`) |
| `counts_by_intent`, `intent_rate*`, `official_rate*`, `target_reached`, `additional_needed`, `agree_incomplete_joint` at the top level of a snapshot / summary | `building_rate.*` and `land_rate.*` (same names inside, `counts_by_result` instead of `counts_by_intent`) |
| public `official_status`, `intent_rate`, `official_rate`, `counts`, `voter_units`, `target`, `target_ratio`, `additional_needed`, `trend`, `provisional_reasons` at the top level | `building.{…}` and `land.{…}` (`status` instead of `official_status`) |
| `agree_incomplete_joint` cell (public + admin) | gone: a 공유 unit below its threshold is counted as 미확인/보류/비동의 |
| a combined rate of any kind | none exists. Never add the two rates together. |

There is **no combined rate**. MIXED never exists at unit level. A zero denominator is never 0% (status
`UNAVAILABLE` / rate `null`). Unknown ≠ 0.

## 1. Vocabulary

- `population`: `"BUILDING"` (건물 동의율: 호 + 단독·근생 owners) or `"LAND"` (토지 동의율: land owners, owner COUNT).
- voter unit id prefix: `B-…` (건물), `L-…` (토지). `V-…` = legacy (before 0012, inactive, read-only).
- `result` / `intent` values: `AGREE | DISAGREE | PENDING | UNKNOWN` (UI: 동의 / 비동의 / 보류 / 미확인).
- Unit result derivation (n members, a AGREE, r UNKNOWN+PENDING, threshold t; t = 1/1 for one owner or a
  PUBLIC agency, policy `joint_rep_threshold` for a PRIVATE 공유 unit): AGREE iff a/n ≥ t; DISAGREE iff
  (a+r)/n < t; else PENDING if any member PENDING, else UNKNOWN. `official` iff verified-AGREE/n ≥ t.

## 2. Owner consent (entered once, counts in both rates)

### `PUT /api/admin/consents/owners/{owner_id}`

Body (all optional except `version`; extra fields → 422, e.g. `joint_agree_count`):

```json
{ "intent": "AGREE", "document_submitted": true, "document_verified": false,
  "confirmed_on": "2026-11-27", "method": "방문", "note": "…", "version": 3 }
```

200:

```json
{
  "consent": { "owner_id": "…uuid", "display_name": "소유자 A", "is_provisional": false,
               "whereabouts_unknown": false, "kind": "PRIVATE",
               "intent": "AGREE", "document_submitted": true, "document_verified": false,
               "confirmed_on": "2026-11-27", "agreed_on": "2026-11-27", "method": "방문", "note": null,
               "version": 4, "updated_at": "…", "updated_by": "…uuid" },
  "units":   [ UnitRow, … ],          // every active unit (both populations) this owner is a member of
  "summary": Summary                   // §4, the new latest snapshot (both rates)
}
```

Errors:
- 403 `forbidden` — READ_ONLY; `document_verified` needs CONSENT_REVIEWER/ADMIN/SUPER_ADMIN; other fields need
  ADMIN/DATA_ENTRY/SUPER_ADMIN.
- 404 `owner consent not found` — the owner has no consent record (no in-scope ownership yet).
- 409 `{"detail":"stale_version","current_version":5}` — reload the owner and retry.
- 409 `{"detail":"OWNER_NOT_IN_ANY_UNIT"}` — the owner is in no active unit (the entry would count nowhere).
- 422 `no fields to update` / `document_verified requires a submitted document` / validation errors.
- Changing `intent` or `document_submitted` clears `document_verified` (unless the same patch re-verifies):
  show "검증이 해제되었습니다. 다시 검증해야 공식 동의율에 반영됩니다."

Do not compute summary deltas client-side; take `summary` from the response (a 공유 result is never guessed).

### `GET /api/admin/consents/owners/{owner_id}` → `{ "consent": OwnerConsent, "units": [UnitRow] }` (404 unknown owner).

A member whose record does not exist yet comes back with `intent: "UNKNOWN"`, `version: null` (editing is not
possible until the next rebuild creates it).

## 3. Units

### `GET /api/admin/consents`

Query: `population` (BUILDING|LAND), `building_id`, `parcel_id`, `owner_id`, `intent` (filters the DERIVED
`result`), `excluded`, `joint` (true = multi-owner units only), `page`, `page_size` (≤200).

```json
{ "items": [UnitRow], "total": 12, "counts": { "BUILDING": 9, "LAND": 3 } }
```

`UnitRow`:

```json
{
  "voter_id": "L-3f…", "population": "LAND",
  "jibun": "신영동 1-1", "building_name": null, "housing_type": null, "dong": null, "ho": null,
  "owner_display_name": "소유자 A, 소유자 B, 소유자 C",
  "parcel_co_owner_counts": [3],
  "excluded": false, "unit_reasons": [], "owner_count": 3, "active": true,
  "result": "UNKNOWN", "agree_count": 2, "verified_agree_count": 0, "official": false,
  "threshold": "3/4", "threshold_num": 3, "threshold_den": 4,
  "members": [OwnerConsent, …]
}
```

Joint line for the UI: `공유 {agree_count}/{owner_count}명 동의 · 기준 {threshold_den}분의 {threshold_num} 이상 → {result}`.
`unit_reasons` may contain `CO_OWNER_COUNTED_SEPARATELY` (policy `land_count_each_coowner` = true).

### `GET /api/admin/consents/{voter_id}/explain`

```json
{ "voter_id": "L-…", "population": "LAND", "active": true,
  "reasons": ["INTENT_ONLY", "JOINT_BELOW_THRESHOLD"], "unit_reasons": [],
  "result": "UNKNOWN", "agree_count": 2, "owner_count": 3, "verified_agree_count": 0, "threshold": "3/4" }
```
Reason codes: `INCLUDED`, `INTENT_ONLY`, `DOCUMENT_NOT_VERIFIED`, `EXCLUDED_WHEREABOUTS_UNKNOWN`,
`JOINT_BELOW_THRESHOLD`. Legacy unit: `{ "voter_id": "V-…", "active": false, "legacy": true, "reasons": ["LEGACY_UNIT"], "unit_reasons": [] }`.

### `GET /api/admin/consents/superseded` (tab "재입력 필요 (이전 방식 기록)", read-only)

Legacy records not migrated to owners (e.g. 공유 units): `{ "items": [ { "voter_id": "V-…", "legacy": true,
"intent": "AGREE", "document_submitted", "document_verified", "confirmed_on", "agreed_on", "method", "note",
"joint_agree_count", "joint_total_count", "migrated_to_owners": false, "superseded_by": ["B-…","L-…"],
"jibun", "building_name", "housing_type", "dong", "ho", "owner_display_name", "excluded", "unit_reasons",
"owner_count", "active", "updated_at", "version" } ], "total": n }`.

### Other screens

- `GET /api/admin/assets/buildings/{id}/units`, `GET /api/admin/assets/units`: each 호's `consent` is its
  **BUILDING** `UnitRow` (or `null`) — read `consent.result` and `consent.members` (not `consent.intent`).
  호 owner assignment also creates the owner's 대지권 LAND ownership (unverified, 1/1 placeholder).
  Replace-provisional-owner responses add `old_owner_id`.
- `GET /api/admin/assets/standalone-buildings`: `consent` = BUILDING `UnitRow` | null, `land_consents` =
  `[UnitRow]` (LAND units of the building's lots). Replace responses add `old_owner_id`.
- GIS parcel detail: `voter_units` = `[UnitRow & { owners: … }]`; map linked units carry `intent` (= the stored
  derived result) and `population`.
- History (`/api/admin/history/consents`): rows have `owner_id` (null for legacy rows), `voter_id` (nullable),
  `migrated_from`, `removed`; filter `owner_id`.
- Validation: `joint_partial` (공유 units with some but not enough agreement) and `legacy_joint_consents`;
  co-owner mismatch compares with `parcel_owner_count`.

## 4. Summary / snapshot (admin)

`Summary` (PUT response, and `GET /api/admin/dashboard` → `latest_snapshot`, which adds `created_at`,
`unverified_asset_count`, `official_list`…):

```json
{
  "as_of": "2026-11-27", "policy_version": 2,
  "provisional": true,                 // true while EITHER rate is provisional
  "reasons": ["LAND_TARGET_NOT_SET"], "blockers": ["OFFICIAL_LIST_UNCONFIRMED"],
  "unverified_breakdown": { … },
  "building_rate": Rate | null,       // null = no current result (pre-0012 snapshot: SNAPSHOT_OUTDATED)
  "land_rate":     Rate | null
}
```

`Rate`:

```json
{
  "population": "BUILDING", "denominator": 80, "voter_units": 82, "excluded_units": 2,
  "counts_by_result": { "AGREE": 40, "DISAGREE": 10, "PENDING": 5, "UNKNOWN": 25 },
  "intent_agree": 40, "intent_rate": 0.5, "official_agree": 30, "official_rate": 0.375,
  "agree_unverified": 10, "provisional": false, "reasons": [],
  "target": { "num": 3, "den": 4, "op": "GTE" },
  "target_reached": false, "additional_needed": 30,
  "joint_units": 4, "joint_partial": 1
}
```

(The dashboard renames `intent_rate_float`/`official_rate_float` to `intent_rate`/`official_rate`; the PUT
`summary` carries the stored names: `intent_rate` = `{num,den}` exact, `intent_rate_float` = number.)
While `provisional`, `official_rate`, `target_reached`, `additional_needed` are `null` — never show a verdict.
The four `counts_by_result` cells sum to `denominator`. `denominator` 0 → show "산정 불가", never 0%.

Rate `reasons`: `PROVISIONAL_POLICY_UNAPPROVED`, `LAND_TARGET_NOT_SET` (approved policy without a land
target — LAND only), `UNVERIFIED_ASSETS`, `ZERO_DENOMINATOR`, plus every blocker. Blockers (apply to BOTH
rates): `OFFICIAL_LIST_MISSING`, `OFFICIAL_LIST_UNCONFIRMED`, `MOCK_DATA_PRESENT`, `AREA_RULE_NOT_IMPLEMENTED`,
and (read side only) `SNAPSHOT_OUTDATED`. Unverified assets are not a blocker code: they give the rate reason
`UNVERIFIED_ASSETS`, with per-kind counts in `unverified_breakdown` (`unverified_ownerships`,
`parcels_without_ownership`, `buildings_without_ownership`, `units_without_ownership`, …).

## 5. Public summary (`GET /api/public/summary`)

```json
{
  "as_of": "2026-11-27", "updated_at": "…", "parcels": 151, "buildings": 113,
  "households": 125, "dwellings": 124, "households_unknown_buildings": 0, "dwellings_unknown_buildings": 0,
  "households_zero_buildings": 83, "exclusive_units": 148, "exclusive_units_buildings": 19,
  "by_housing_type": [ { "type": "다세대", "count": 58 }, { "type": "기타", "count": { "suppressed": true, "lt": 5 } } ],
  "data_source": "REAL", "basis_note": "…", "min_cell": 5,
  "building": PopulationSummary,
  "land": PopulationSummary
}
```

`PopulationSummary`:

```json
{
  "population": "LAND", "voter_units": 96,
  "counts": { "agree": 41, "disagree": 12, "pending": 9, "unknown": 34 },
  "intent_rate": 0.427, "official_rate": null,
  "status": "PROVISIONAL",                       // PROVISIONAL | OFFICIAL | UNAVAILABLE
  "target_ratio": null,                           // OFFICIAL with a target only
  "target": null,                                 // approved target {num,den,op} in any status; null = not set
  "additional_needed": null, "intent_rate_band": null,
  "trend": [ { "date": "2026-11-26", "intent_rate": 0.41 } ],
  "provisional_reasons": ["토지 목표 동의율 미설정 (잠정)"],
  "suppressed": false
}
```

Small-cell hiding is per population (a hidden cell in one block does not hide the other). Pre-0012 snapshot →
both blocks `UNAVAILABLE` with reason "재계산 전 이전 결과 (잠정)". Land target missing → `target: null`,
reason "토지 목표 동의율 미설정 (잠정)" (UI copy: "토지 목표 동의율은 정책에서 정해지면 표시됩니다").

(0017) Each block also has `interim_target`: the approved policy's optional interim (1차) 건물 target `{num, den, op}`
(then `target` is the final, 2차 one); `null` without one and always `null` for `land`. A marker only — no interim
verdict is published (`docs/09` §0.4, `public-dashboard.md` (0017)).

## 6. Policy (`GET /api/admin/policies`, `PUT /api/admin/policies`, approve unchanged)

New fields (output): `land_target_ratio` ("3/10" | null), `land_target_num`, `land_target_den`,
`land_target_op` ("GTE" | "GT" | null), `land_count_each_coowner` (bool, default false = statute: 공유자 1인).
Input (`PolicyIn`): `land_target_ratio` (exact string `"3/10"` or decimal string `"0.3"`, same as `target_ratio`; | null) and `land_target_op` must be given together
(422 otherwise); `land_count_each_coowner` bool. The land target is **never seeded or suggested**; an approved
policy without it leaves the 토지 rate 잠정 (`LAND_TARGET_NOT_SET`). The settings dialog section 5 already
implements this (`frontend/components/admin/TargetRateDialog.tsx`).

## 6a. (Item S) Owner-unknown assets and the lower bound

- Snapshot `building_rate` / `land_rate` (and the PUT `summary`): `unassigned_assets` (int: in-scope assets of the
  population with NO owner — 건물: 호 without UNIT owner + 호 없는 건물 without BUILDING owner; 토지: building-less
  지목 대 without LAND owner), `denominator_all` (= `denominator` + `unassigned_assets`), `rate_all` `{num,den}` | null and
  `rate_all_float`. Dashboard `latest_snapshot.*_rate`: `unassigned_assets`, `denominator_all`, `rate_all` (float).
  All absent/null in snapshots written before item S (show the owner-known figure then).
- Public `building` / `land`: `unassigned_assets` (Count: int or `{suppressed, lt}`; null = unknown) and `rate_all`
  (float | null; null when withheld by the small-cell rule or nothing at all).
- UI: while `status` is PROVISIONAL and `unassigned_assets > 0`, the headline is `rate_all` with the caption
  "소유자 미지정 n곳은 각각 미확인 1명으로 계산한 최소 수치" and the second line "소유자가 확인된 m곳 기준 x%"
  (`intent_rate`). UNAVAILABLE (no owner-known unit) → 산정 불가 + "소유자 미지정 n곳". OFFICIAL is unchanged.
- The public page no longer renders `provisional_reasons` (still sent; the admin dashboard shows the reasons).
- **(Full basis, UI)** While the headline is `rate_all`, every population figure on both dashboards uses
  units + unassigned: 동의 대상 = `denominator_all` (public: `voter_units + unassigned_assets`), 미확인 = unknown +
  unassigned, shares of that total. One helper: `frontend/lib/public.ts::fullBasisCounts` (admin via
  `lib/dashboard.ts::dashFullBasis`). No new field was needed.

## 6b. (Item S) Trend points on the headline's basis

- Public `building.trend[]` / `land.trend[]`: `{date, rate, basis}` (was `{date, intent_rate}`). `basis: "ALL"` =
  that day's snapshot carries `unassigned_assets` and `rate` is its `rate_all` (= `intent_rate` when nothing is
  unassigned); `basis: "OWNER_KNOWN"` = a snapshot written before item S, `rate` = its owner-known `intent_rate`
  (never re-computed or guessed). UI: one line for ALL, separate unjoined markers for OWNER_KNOWN.
- Hiding: an ALL day is dropped when `rate_all_withheld` (its denominator, a unit cell, the unassigned count, the
  numerator or its complement is a small cell) — the owner-known figure is never substituted; an OWNER_KNOWN day uses
  the old `rate_withheld` rule; a block with a hidden cell still has `trend: []`. `PUBLIC_MIN_CELL=1` hides nothing.
  A day with `rate_all` null (nothing at all) has no point (never 0%). Only `api/public.py::_trend` and
  `schemas/public.py::TrendPoint` changed; the admin dashboard has no trend.

## 6b. (0014) Policy option exclude_public_owners

- Policy field `exclude_public_owners` (bool, default **false** = statute). PolicyIn/Out; `GET /policies` `active`
  and the snapshot `policy` block carry `exclude_public_owners: true` **only when it is on** (absent = false).
- On: owners of kind PUBLIC create no unit in either population. Snapshot / dashboard rates gain
  `excluded_public_units` (int, per population) — absent while the option is off.
- Owner rows in `GET /assets/units`, `/buildings/{id}/units`, `/standalone-buildings`, `/land-only-parcels` carry
  `kind` (PRIVATE | PUBLIC): show '산정 제외(공공)' when `active.exclude_public_owners` is true and kind is PUBLIC.
- Public summary: `public_agency_excluded` (bool) — only for the reading-guide note.

## 7. (0013) Which parcels the 토지 동의율 covers

- Policy field `land_include_building_lots` (bool; PolicyIn/Out, default **false**). false = the 토지 population is
  the in-scope parcels **without a building** (the '토지만 있는 필지' list, any 지목, owner assigned); true = owners of the
  lots under buildings are counted too.
- Snapshot `land_rate.land_basis`: `"BUILDINGLESS"` | `"ALL_LOTS"` (dashboard `latest_snapshot.land_rate.land_basis`;
  a land rate stored before 0013 is reported as `"ALL_LOTS"`). Not present on `building_rate`.
- Public `land.land_basis`: same values (`building.land_basis` is null). UI copy: BUILDINGLESS → "건물이 없는 토지의
  소유자 동의율", ALL_LOTS → "건물이 서 있는 필지의 토지 소유자 포함".
- `policy.land_include_building_lots` is also in the snapshot's `policy` block.
- Zero land units → `land_rate.denominator` 0, reason `ZERO_DENOMINATOR`, public `status: "UNAVAILABLE"`: show 산정 불가.
