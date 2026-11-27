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
5. **데이터 현황** — (I) 건축물대장 기준 세대수/가구수 + 전유부(호) 수 with their notes, 유형 미분류, 대조 실패,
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
