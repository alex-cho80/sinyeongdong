# 목표 동의율 (`/admin/settings` 산정 정책 탭 맨 위 + 종합 대시보드 요약) — page rules (item N)

Guidance: `ui-ux-pro-max` (`search.py "admin settings form dialog fraction input confirm approval versioned diff" --domain ux`,
`"modal dialog focus escape confirmation destructive"`, `"form validation inline error required"`, `"empty state call to action"`,
`--stack shadcn "form dialog radio fieldset"`): visible labels (never placeholder-only), inline errors with `role="alert"` next to
the field, required marked in the label, confirmation before an irreversible action, loading → success/error feedback, helpful
empty state with the next action, 44px targets. Colours: MASTER `pub-*` tokens + consent tokens (변경 = 보류 ochre, 승인됨 = 동의 green).
Sources: `frontend/components/admin/TargetRateCard.tsx`, `TargetRateDialog.tsx`, `TargetRateSummary.tsx`, `frontend/lib/targetRate.ts`.

- **Card**: the APPROVED target large ("75% 이상 (3/4)" — the exact fraction is always shown; "약 66.67%" when the percentage
  is not exact), 승인됨 · 정책 버전 chip, 승인 시각·사람, 근거 법령 (links open in a new tab, `noopener`), 변경 사유; the newest
  pending draft in an ochre box with "초안 승인 (버전 n)" and "이 초안에서 고쳐 새 버전 만들기"; empty state
  "목표 동의율이 아직 설정되지 않았습니다 [설정하기]". The existing 정책 버전 table stays below.
- **Dialog** (one scrolling column, numbered sections so a later **토지 면적 동의율** section slots in after 4 without
  redesign — not built): 시작 값 (빈 양식 / 이전 버전 값: 버전 n — explicit; default the approved version when editing) →
  1 목표 동의율 (분자/분모 + live "= 75%", whole-% shortcut) → 2 판정 방식 (이상/초과 cards + computed example
  "80명 중 60명이면 달성") → 3 공유 대표 기준 → 4 면적 요건 (예 → warning, 승인 불가) → 5 법령 근거 rows → 6 변경 사유
  (필수, counter) → diff table vs the approved version (changed rows ochre + "변경" badge) → 취소 / 초안 저장 / 저장 후 승인
  (second confirmation, alertdialog).
- **Dashboard summary**: one compact row under the page title; the settings link only for SUPER_ADMIN.
- **(0017) 1차 목표 (건물, 선택)**: a bordered sub-block at the end of section 1 with its own fraction inputs
  (`1차 목표(건물) 분자/분모`, live percent echo). Optional and empty unless the chosen earlier version had one; inline
  errors "1차 목표는 최종(2차) 목표 동의율보다 작아야 합니다." / "1차 목표를 쓰려면 최종(2차) 목표 동의율도 입력하세요.";
  uses the 판정 방식 of section 2. The diff table has a `1차 목표 (건물)` row, the confirm dialog a `새 1차 목표(건물)`
  line. The card shows `2차(최종) 목표` before the large value when an interim target exists and a `1차 목표 (건물)` row
  (`미설정` without one); the dashboard summary and pending-draft lines read `1차 51% 이상 (51/100) · 2차 75% 이상 (3/4)`.

| State | 1280 |
|---|---|
| Empty | ![](../screens/settings-target-empty-1280.png) |
| Dialog (top) | ![](../screens/settings-target-dialog-top-1280.png) |
| Dialog (diff, actions) | ![](../screens/settings-target-dialog-diff-1280.png) |
| Approved + change notice | ![](../screens/settings-target-approved-1280.png) |

Screens: `SCREENSHOTS=1 npx playwright test e2e/settings.spec.ts` (synthetic values typed by the test, not product defaults).
