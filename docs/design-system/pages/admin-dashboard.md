# Admin Dashboard (`/admin`, 종합 대시보드) — page rules (overrides MASTER.md)

Implemented 2026-11-28 (item J). Guidance: `ui-ux-pro-max`
(`search.py "government admin operations dashboard data-dense work queue status" --design-system --page admin-dashboard`,
plus `--domain ux` tables / empty states, `--domain chart` KPI, `--stack shadcn`): pattern **Data-Dense + Drill-Down**;
semantic tables (thead/tbody, caption) with horizontal scroll on narrow screens; helpful empty states with the next
action; feedback for every async state. Source: `frontend/components/admin/DashboardView.tsx`.

## Hierarchy (mobile-first order)

1. Title + one-line purpose + primary actions (동의 입력, 공공데이터 연계; 44px).
2. **최근 산정 결과** (xl: 2/3) — the two rate cards (same RateBar as public: 잠정 / 공식 / 미확정 chip, 산정 불가
   never 0%), then **잠정 사유** in plain Korean, each with the link that fixes it (편입 필지 목록 / 구청 확인 /
   시험 데이터 / 소유권 미확인 / 정책 승인 / 임시 소유자 n명), then the **composition** (the public component with
   the admin's raw counts — 공유자 동의 확인 중 separate; shares and bar hidden when the rate is 산정 불가).
3. **해야 할 일** (xl: 1/3, sizes to content) — derived from real state: 연결 시험, 편입 필지 목록 구청 확인,
   소유자 미지정 호, 건물 유형 미분류, 데이터 검증 경고(+잠정 사유), 임시 소유자 확정; open items first, state in
   words (icon + sr-only 완료/할 일), "처리하기 →" link per open item.
4. **자료 확보 현황** — 필지 도형 n/N, 건물 이름 n/N (mini bars), 호 목록 n건물 (전유부 n호), 소유자 n (임시 n).
5. **데이터 현황** — (I, S-4) one small **참고(대장 기재값)** card (세대수 / 가구수 as small items + "동의 대상 수가 아닙니다"
   and the 0/빈 값 caveat; no big 전유부(호) number — the 호 count lives in the 건물 동의 대상 composition line), 유형 미분류, 대조 실패,
   임시 소유자, 경계, 출처별 건수.
6. **공공데이터 연결 상태** + **최근 작업** (last 5 syncs and imports: time, kind, result, counts — never file
   names, error texts or row values).
7. 면적 지표, 주민 화면 미리보기.

States: skeletons in the final layout; error card with "다시 시도"; no snapshot → "아직 산정된 결과가 없습니다" with
the next step; no activity → "아직 동기화나 가져오기 기록이 없습니다". No personal data anywhere on the page.
Colours: MASTER `pub-*` tokens; the admin shell keeps the system font (Pretendard stays public-only).

## Screens (Playwright `SCREENSHOTS=1 npx playwright test e2e/admin-dashboard.spec.ts`)

| State | 375 | 1280 |
|---|---|---|
| Empty DB | ![](../screens/admin-dashboard-empty-375.png) | ![](../screens/admin-dashboard-empty-1280.png) |
| Working state (e2e seeder) | ![](../screens/admin-dashboard-working-375.png) | ![](../screens/admin-dashboard-working-1280.png) |

<details><summary>Generated skill output (reference)</summary>

# Admin Dashboard Page Overrides

> **PROJECT:** 신영동 동의현황
> **Generated:** 2026-11-27 17:23:22
> **Page Type:** Dashboard / Data View

> ⚠️ **IMPORTANT:** Rules in this file **override** the Master file (`design-system/MASTER.md`).
> Only deviations from the Master are documented here. For all other rules, refer to the Master.

---

## Page-Specific Rules

### Layout Overrides

- **Max Width:** 1400px or full-width
- **Grid:** 12-column grid for data flexibility

### Spacing Overrides

- **Content Density:** High — optimize for information display

### Typography Overrides

- No overrides — use Master typography

### Color Overrides

- No overrides — use Master colors

### Component Overrides

- Avoid: Leave UI frozen with no feedback
- Avoid: No feedback after submit
- Avoid: Break browser/app back button behavior

---

## Page-Specific Components

- No unique components for this page

---

## Recommendations

- Effects: Hover tooltips, chart zoom on click, row highlighting on hover, smooth filter animations, data loading spinners
- Animation: Use skeleton screens or spinners
- Forms: Show loading then success/error state
- Navigation: Preserve navigation history properly

</details>

## (0012) Two rate cards — 건물 / 토지 (supersedes item 2 above)

Contract: `two-rates-api.md` §4 (`latest_snapshot.building_rate` / `land_rate`, no combined rate).
Source: `components/admin/DashboardView.tsx` (`RateCard`, `RateTable`, `Reasons`), `TargetRateSummary.tsx`.

- **목표 동의율 summary** lists both approved targets: `건물 75% 이상 (3/4)` and `토지 30% 이상 (3/10) · 소유자 수
  기준`, or `미설정 — 토지 동의율은 잠정입니다`; a pending draft shows both.
- **Two cards** (lg: side by side; one RateBar each): chip 잠정 / 공식 / 미확정, the 의사 확인 기준 figure and bar with
  the **target marker whenever that population has an approved target** (`목표 75%`; the target is policy, not a
  verdict — aligned with the public page), and a verdict line only for an OFFICIAL result (`공식 동의율 61.2% · 목표까지
  37단위 더 필요` / `… 목표 30% 이상 (10분의 3) 도달`); provisional → `잠정 — 목표 75% 이상 (4분의 3), 잠정이라 도달
  여부는 판정하지 않습니다` or `잠정 — (토지) 목표가 정해지지 않았습니다`. The admin keeps the fraction.
- **Blockers per rate** (`rate-blockers-{BUILDING|LAND}`): that rate's `reasons`, each in plain Korean with the fixing
  screen (편입 필지 목록 → 공공데이터 연계, 시험 데이터 / 소유권 미확인 → 데이터 검증, 정책 승인 → 시스템 설정,
  `LAND_TARGET_NOT_SET` → `시스템 설정#target-rate` "토지 목표 입력", `ZERO_DENOMINATOR` → 소유자 관리). The
  snapshot list below the cards keeps only codes no card carries (e.g. `SNAPSHOT_OUTDATED` with both rates null) and
  `임시 소유자 n명`.
- **Composition bar** (admin raw counts, pattern + colour; hidden when the rate is 산정 불가) and a **small table** per
  population (`rate-table-*`, caption "… 단위 집계"): 동의 대상 (제외 n), 동의 / 비동의 / 보류 / 미확인 with the share of
  the denominator (no share when the rate is undetermined), `공유 기준 미달 (위 칸에 포함)` linking to 데이터 검증, and
  `공유 단위 n`.
- Note under the cards: "두 동의율은 따로 계산하며 합치지 않습니다. 건물과 토지를 함께 가진 소유자의 동의는 두
  동의율에 모두 반영됩니다."

### Screens (0012; `SCREENSHOTS=1 npx playwright test e2e/admin-dashboard.spec.ts`)

| State | 375 | 768 | 1280 |
|---|---|---|---|
| Empty DB | ![](../screens/admin-dashboard-empty-375.png) | ![](../screens/admin-dashboard-empty-768.png) | ![](../screens/admin-dashboard-empty-1280.png) |
| Working (e2e seeder; no approved policy → 잠정/미확정) | ![](../screens/admin-dashboard-working-375.png) | ![](../screens/admin-dashboard-working-768.png) | ![](../screens/admin-dashboard-working-1280.png) |
| Official both (synthetic snapshot, page.route) | ![](../screens/admin-dashboard-official-both-375.png) | ![](../screens/admin-dashboard-official-both-768.png) | ![](../screens/admin-dashboard-official-both-1280.png) |
| 토지 목표 미설정 (synthetic snapshot) | ![](../screens/admin-dashboard-land-target-missing-375.png) | ![](../screens/admin-dashboard-land-target-missing-768.png) | ![](../screens/admin-dashboard-land-target-missing-1280.png) |
| (S) 소유자 미지정 → 최소 수치 (synthetic) | ![](../screens/admin-dashboard-unassigned-lower-bound-375.png) | — | ![](../screens/admin-dashboard-unassigned-lower-bound-1280.png) |

(S) Each rate card: the bar shows the lower bound `rate_all` while `unassigned_assets > 0` (not OFFICIAL). The 잠정
reasons with their fixing links stay here.

**(S, full basis — supersedes the two sentences and the separate row, 2026-11-28, user decision).** While the bar is
the lower bound, the whole card uses the same population (`dashFullBasis` → `fullBasisCounts` in `lib/`, the helper
the public page uses too):

| 구분 | 단위 | 비율 |
|---|---|---|
| 동의 대상 — *소유자 확인 137 · 미지정 108* | 245 (`denominator_all`) | (제외 n) |
| 동의 | 116 | 47.3% (= the bar) |
| 비동의 | 16 | 6.5% |
| 보류 | 4 | 1.6% |
| 미확인 *(소유자 미지정 108 포함)* | 109 | 44.5% |

- The split is told inside the table (the small line under 동의 대상 and the annotation under 미확인); the two
  sentences under the headline ("…최소 수치", "소유자가 확인된 m곳 기준 x%") and the separate '소유자 미지정' row are
  gone. The composition bar uses the same cells. The owner-known rate (84.7%) is no longer shown on the card.
- Shares: each rounded on its own to one decimal (the headline's rounding; sum 100.0 within ±0.2, e.g. 99.9);
  `0.1% 미만` for a non-zero count that would round to 0.0; no shares while the rate is undetermined.
- OFFICIAL, nothing unassigned (0), an older snapshot without the count, or UNAVAILABLE (no owner-known unit): the
  owner-known table as before (with the '소유자 미지정 … 전체 n' row when the count is known).
- The 종합 대시보드 has no KPI cards of its own; the '동의 대상' split lives in this table. `추가 필요 동의`/verdict stay
  OFFICIAL-only. 주민 화면 미리보기 now shows the public headline figure (the lower bound while it applies).
- Merge note: the per-rate table is `RateTable` in `DashboardView.tsx`; a '산정 제외(공공)' row from another branch
  goes next to the 동의 대상 row and is unaffected by the full-basis cells.

The synthetic shots replace only `latest_snapshot`; the 목표 동의율 summary above them still reads the (empty) e2e
policy table, so it says "아직 설정되지 않았습니다" there.

## (S-4) 건물 동의 대상 composition line

- Under '동의 대상' in the 건물 table (`rate-composition-BUILDING`, small muted text, below the 소유자 확인 · 미지정 split):
  "공동주택 호 148 + 단독·근생 건물 98 = 246곳 · 한 사람이 여러 곳 소유 −1 → 245". Built by `lib/dashboard.ts::compositionLine`
  from the snapshot's `building_rate.composition` (admin payload only). A '−n' step only when n > 0 (소재불명 등 산정 제외 −k
  when present); '→ total' only when the steps reach the figure the row shows; unknown merge (null) → parts only, no arrow.
  No line for 토지 or for snapshots written before S-4.
- The register 세대수/가구수 are demoted to one 참고 card so they no longer read as competing population counts.
