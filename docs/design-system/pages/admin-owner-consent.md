# 소유자별 동의 입력 (0012 UI) — page notes

Screens: 세대·건물 소유자/동의 (`/admin/units`, tabs 공동주택 호 / 단독·건물 / 토지만), 동의 대상자 관리
(`/admin/consents`, tabs 건물 / 토지 / 재입력 필요), 소유자 관리 (`/admin/owners`). API: `two-rates-api.md`.
Rules: `docs/09` §0. UX pass: `ui-ux-pro-max` (`search.py "data table inline edit badge chip status mobile card"
--domain ux`, `"aria label form group fieldset color not only indicator" --domain ux`): cards below 768px,
text with every colour, a label per control, 44px targets on cards, loading → saved/failed feedback.

## Per-owner select

- One select per **owner**, labelled `<소유자 이름> 동의` — the masked name where the list masks names
  (cross-building 호 list, 단독·건물, 토지만), the plain name where the page already shows it (one building's
  호 list, 동의 대상자 관리, 소유자 관리). A provisional owner's placeholder name is never masked. A 호 / 건물 /
  필지 without an owner keeps one select labelled `<행> 동의 상태` (choosing opens the provisional-owner confirm).
- Single owner: the same inline select as before. 공유: a framed block per co-owner (name, chips, select), the
  heading `공유자 n명 — 공유자마다 동의를 따로 입력합니다` and the derived line
  `건물 단위 결과: ● 미확인 (공유자 3명 중 2명 동의 · 대표 기준 4분의 3 이상 미달 → 미확인)`. 충족/미달 is an exact
  integer comparison of agree/n with the unit's `threshold_num/threshold_den`; the result word is always the
  server's `result`. There is no co-owner count input any more.
- Saving: `저장 중…` under the select, an `aria-live` "저장됨"/"저장 실패"; a failed save (409 stale_version,
  409 OWNER_NOT_IN_ANY_UNIT, 403, 422, network) reverts that owner's value with the message from `lib/consents.ts`
  `MSG` (network errors offer 다시 시도). The value chosen in the 세대·건물 tabs is dropped on failure.

## Populations

- Chips `건물` / `토지` (neutral outline chips, text, `sr-only` prefix "반영 동의율:") beside each owner: the
  populations of the owner's active units (`GET /api/admin/consents/owners/{id}`, cached 30 s, refreshed by the
  PUT answer and every owner/ownership change). While loading: "반영 동의율 확인 중…"; none: "반영되는 동의율 없음".
- Both: `한 번 입력한 동의가 건물·토지 동의율에 함께 반영됩니다.` One only: `건물 동의율에만 반영됩니다 (토지 소유
  없음).` / `토지 동의율에만 …`. 소유 정보 rows carry the chip of the rate the asset feeds (건축물·전유부 → 건물,
  토지 → 토지).
- 세대·건물 summary line counts 동의 per tab; 건물 units and 토지 units are never added together.

## 동의 대상자 관리

Two rate cards (ConsentSummaryStrip, props unchanged), tabs 건물 / 토지 (with denominators) / 재입력 필요. Table
≥ 768px: one row per owner (소유자 · 반영 동의율, 동의 상태, 동의서 제출, 검증, 확인일, 방법, 비고, 최종 수정) and the
unit cells (위치·식별번호, 단위 결과 + 공유 line + 공식 미반영/소재불명/공유지연명 notes, 근거). Below 768px: a card per
unit (place, id, 근거, result block) with a block per owner holding the same controls and labels. Empty state per
population (토지 → 토지만 tab link).

## Screens

| State | 375 | 1280 |
|---|---|---|
| 토지만 tab: owner of a building and land, one 동의 | ![](../screens/admin-owner-consent-land-375.png) | ![](../screens/admin-owner-consent-land-1280.png) |
| 공동주택 호: 공유자 3명, 2명 동의 (미달 → 미확인) | ![](../screens/admin-owner-consent-joint-375.png) | ![](../screens/admin-owner-consent-joint-1280.png) |
| 동의 대상자 관리 토지 tab (owner of a building and a bare lot) | ![](../screens/admin-consents-land-tab-375.png) | ![](../screens/admin-consents-land-tab-1280.png) |
| 동의 대상자 관리 토지 tab: 공유 대지 of 3 호 owners, 3/3 동의 (consent-entry spec) | ![](../screens/admin-consents-land-375.png) | ![](../screens/admin-consents-land-1280.png) |
| 동의 대상자 관리 건물 tab (consent-entry spec) | ![](../screens/admin-consents-building-375.png) | ![](../screens/admin-consents-building-1280.png) |

Also refreshed: `admin-owners-tabs-*` (summary line: 동의 per tab) and `admin-standalone-*` (owner chips).
