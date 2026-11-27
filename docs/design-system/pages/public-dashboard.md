# Public Dashboard (`/`) — page rules (overrides MASTER.md)

Implemented 2026-11-27 (item H). Source: `frontend/components/public/*`. Data rules are unchanged
(two rates, 산정 불가 never 0%, 공식 badge only with a number, small-cell "5 미만", 미확인 ≠ 비동의,
보류 ≠ 미확인, 공유자 동의 확인 중 cell, 세대수/가구수 "—" + "n건 미확인", provisional reasons,
data-source banner, 30 s polling, no new data).

## Layout (mobile-first reading order)

1. **Header** — eyebrow "주거환경개선지구 해제 동의현황", h1 = the zone name (`NEXT_PUBLIC_SITE_TITLE`, unchanged),
   "링크로만 공개되는 현황 · 주민 조회 전용", and 산정 기준일 / 마지막 갱신 (minute precision, KST).
2. **Hero** (lg: 3/5 + 2/5) — *의사 확인 기준 동의율* as the headline figure (text-6xl/7xl) with a thick
   progress bar; the **동의 기준 marker** only when the API returns a policy target and the result is
   not UNAVAILABLE (never hard-coded). Under it the **composition**: a segmented bar (only when every
   cell is a number and there is a target; a suppressed cell makes shares unknowable) and the legend
   cards (count + share). Next to it the *공식(잠정) 동의율* card with a 잠정 / 공식 / 미확정 chip, the
   reason in plain Korean, the provisional reasons list and the target ratio.
3. **KPI row** — 전체 동의 대상, 추가 필요 동의, 전체 필지, 전체 건축물, **건축물대장 기준 세대수 / 가구수** (ⓘ "대장에 0 또는 빈 값인 단독주택이 있어 실제 세대수와 다를 수 있습니다", 0으로 적힌 건축물 수), **전유부(호) 수** ("호 목록을 가져온 건축물 n개 기준 · 주거용이 아닌 호가 포함될 수 있음"; 없으면 —) — (I), never shown as the actual 세대수 (2 / 3 / 4 columns).
4. **Trend** (ECharts line, sr-only table) and **건축물 유형별** (bars, suppressed buckets labelled, sr-only table).
5. **현황 읽는 법** — four plain-language points + "산정 기준 보기" (basis note).
6. Footer — 조회 전용 · 개인정보 비공개.

States: loading skeletons in the final layout; **empty DB** → "아직 집계할 자료가 없습니다" panel in the
hero (the legend keeps its real zeros, no bar, no %); **provisional** → 잠정 chip + reasons box;
**official** → 공식 chip + target marker.

## (K) Readability pass — three states for a missing rate (2026-11-28)

A missing rate is never "0%" and never just "산정 불가":
- **아직 자료 없음** — no consent target yet (empty DB) + the empty-state panel.
- **일부 집계 비공개** — a cell below 5 is hidden, so the rate is withheld ("5 미만 구간이 있어 비율을 표시하지
  않습니다."); the visible count stays prominent ("동의 확인 45건"); hidden cells stay "5 미만".
- **산정 불가(검증 전)** — official not computable yet (unverified / list not confirmed).

The 목표 동의 비율 row and the 동의 기준 marker appear only when an approved policy has a target. The two rate
cards sit side by side (balanced height); the composition is its own full-width "동의 현황" card (one legend
row on large screens). Body text 16px (`text-base`, `max-w-prose` in the guide), numerals larger, shorter
definitions on the cards; the explanations live in "현황 읽는 법". Admin: only the 정책 승인 reason says
"목표 비율은 시스템 설정 → 동의 정책에서 입력".

## (M) One hero: 달성 동의율 + 목표 동의율 — supersedes the layout above

Design pass with `ui-ux-pro-max` (`--domain chart "progress toward goal bullet gauge target"` → *Bullet chart*:
one bar + a dark target marker, value labelled beside it; `--domain ux` → progress indicator, 44px touch targets,
mobile-first). Source: `components/public/ConsentHero.tsx`, `PublicDashboard.tsx`.

1. **Header, source banner, 산정 기준일/마지막 갱신** — unchanged.
2. **Hero** (one card, top accent border; md+: 달성 left, 목표 right with a divider; mobile: stacked)
   - **달성 동의율** (h2) → big numeral (text-6xl/7xl, tabular) + basis line: `의사 확인 기준 · 잠정` while
     PROVISIONAL; `공식 동의율 · 의사 확인 기준 n%` only when OFFICIAL **with** a number; an OFFICIAL result whose
     official rate is withheld shows the 의사 확인 기준 figure labelled `의사 확인 기준` + "공식 동의율은 일부 집계
     비공개로 표시하지 않습니다". The provisional 공식(잠정) number is no longer shown anywhere.
   - **목표 동의율** (h2) → `4분의 3 이상` (text-4xl/5xl) + `75% · 승인된 정책 기준` — only from the API's `target`
     (the approved policy; never hard-coded, shown in any status). Without one: a quiet one-line
     `ⓘ 목표 동의율은 정책 승인 후 표시됩니다` at the foot of the hero (not a data row, no heading).
   - **One thick bar** (h-6, the 달성 fill) with the **목표 marker** (3px navy line, label `목표 75%`, kept inside
     the card at either end) only with a target. `role=progressbar`, `aria-valuetext="61.2%, 목표 75%"`.
   - **Verdict line**: OFFICIAL with a number → `목표까지 13.8%p` (+ `추가 동의 37건 필요` from `additional_needed`)
     or `목표 동의율에 도달했습니다 (공식)` (additional_needed 0, else the op: GTE ≥ / GT >; GT equality is "0.1%p 미만").
     PROVISIONAL with a target → "잠정 수치라 목표 도달 여부는 판단하지 않습니다" — never 달성/미달 for provisional numbers.
   - **Missing rate** keeps the three (K) headlines (`아직 자료 없음` + empty panel, `일부 집계 비공개` + reason +
     `동의 확인 45건`, `산정 불가(검증 전)`), no bar. With `PUBLIC_RATE_BAND_ENABLED` the withheld state adds a
     soft box `45% 이상 · 의사 확인 기준` + "가려진 집계를 가장 크게 잡아 계산한 최솟값입니다. 정확한 비율이 아닙니다."
   - 공식 동의율이 아닌 이유 (amber box) stays in the hero while PROVISIONAL.
3. **자세한 현황 보기** — a native `<details>` (keyboard/AT support without a JS button; the summary is ≥48px,
   full width, chevron rotates with `motion-reduce:transition-none`, global focus ring). Inside, unchanged:
   동의 현황 composition, KPI cards (incl. 건축물대장 기준 세대수/가구수, 전유부(호) 수), trend, 건축물 유형별,
   현황 읽는 법 (+ the `‘n% 이상’` point only while a band is shown). **Collapsed below 1024px, open from 1024px**
   (UX call: on a phone the hero answers "how far are we?" in one screen; on a desktop the committee reads the
   detail anyway and the hero still leads). The reader's toggle survives the 30 s polls (component state).
   ECharts resize when opened (ResizeObserver).

Checks kept: contrast (navy/ink/muted on white/#F8FAFC ≥ 4.5:1; marker navy on slate-200 ≥ 3:1), 44px targets,
375/768/1280 without horizontal scroll (asserted), no external requests, Pretendard self-hosted, reduced motion.

## Checks

- Text contrast >= 4.5:1 (ink 19.3, muted 7.2, accent 5.7 on #F8FAFC); segments >= 3:1 non-text.
- 44px targets (the only control, "산정 기준 보기", is min-h-11); visible focus ring (global).
- 375 / 768 / 1280: no horizontal scroll (asserted in `e2e/public-screens.spec.ts` and `e2e/public.spec.ts`).
- No external requests (fonts self-hosted; e2e "makes no third-party requests").

## Screens (light theme, Playwright, `SCREENSHOTS=1 npx playwright test e2e/public-screens.spec.ts`)

| State | 375 | 768 | 1280 |
|---|---|---|---|
| Empty DB (seeder clear) | ![](../screens/public-empty-375.png) | ![](../screens/public-empty-768.png) | ![](../screens/public-empty-1280.png) |
| Provisional, synthetic MOCK seed (`e2e/seed_public_mock.py`) | ![](../screens/public-provisional-375.png) | ![](../screens/public-provisional-768.png) | ![](../screens/public-provisional-1280.png) |
| Suppressed — the user's case (동의 45, 비동의/보류 5 미만, 미확인 0), synthetic | ![](../screens/public-suppressed-375.png) | ![](../screens/public-suppressed-768.png) | ![](../screens/public-suppressed-1280.png) |
| (M) Suppressed + band flag (`intent_rate_band` 45), synthetic | ![](../screens/public-suppressed-band-375.png) | ![](../screens/public-suppressed-band-768.png) | ![](../screens/public-suppressed-band-1280.png) |
| (M) Official with the approved target 4분의 3 이상, synthetic (page.route) | ![](../screens/public-official-target-375.png) | ![](../screens/public-official-target-768.png) | ![](../screens/public-official-target-1280.png) |
| (M) No approved target, provisional with numbers, synthetic (page.route) | ![](../screens/public-no-target-375.png) | ![](../screens/public-no-target-768.png) | ![](../screens/public-no-target-1280.png) |

(M) shots are of the first load: 375/768 show the details collapsed, 1280 open. The provisional row now carries
the seed's synthetic approved 3/4 target (marker, no verdict).
