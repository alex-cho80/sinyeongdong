# Pretendard (self-hosted, public dashboard only)

- Source: npm package `pretendard@1.3.9` (https://github.com/orioncactus/pretendard), files
  `dist/web/static/woff2-subset/Pretendard-{Regular,SemiBold,Bold}.subset.woff2` — the author's own
  prebuilt subsets, **unmodified** (the licence reserves the font name "Pretendard", so we do not
  subset or alter the files ourselves).
- Licence: SIL Open Font License 1.1 — full text in `LICENSE.txt` (copied unchanged from the package).
- Weights used: 400 (Regular), 600 (SemiBold), 700 (Bold). Served from this origin only (CSP
  `font-src 'self'`); no external font request is ever made. Used only by the public dashboard
  (`.font-public`), the admin screens keep the system font stack.
