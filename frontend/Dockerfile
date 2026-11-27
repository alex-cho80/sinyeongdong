# Base image pinned by tag; for production builds also pin the digest
# (node:22-alpine@sha256:<digest>, see `docker buildx imagetools inspect node:22-alpine`).
#
# Stages:
#   build  production `next build` (BACKEND_URL is baked into the /api rewrite at build time)
#   prod   runtime: built app + production node_modules, unprivileged, `node server.mjs`
#   dev    (LAST = default target) the dev server used by docker-compose.yml with a bind mount

# ---- production build ------------------------------------------------------------------------
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
ARG BACKEND_URL=http://backend:8000
ARG NEXT_PUBLIC_SITE_TITLE=
ENV BACKEND_URL=$BACKEND_URL NEXT_PUBLIC_SITE_TITLE=$NEXT_PUBLIC_SITE_TITLE \
    NODE_ENV=production NEXT_TELEMETRY_DISABLED=1
# NEXT_PUBLIC_E2E is never set here: the e2e inspection hook is compiled out of this bundle.
# `typescript` (same locked version) is kept after the prune: Next transpiles next.config.ts at
# server start and would otherwise try to `yarn add` it into the read-only image.
RUN npx next build \
    && cp -a node_modules/typescript /tmp/typescript \
    && npm prune --omit=dev \
    && mv /tmp/typescript node_modules/typescript

# ---- production runtime ----------------------------------------------------------------------
FROM node:22-alpine AS prod
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000
COPY --from=build --chown=root:root /app/package.json /app/server.mjs /app/next.config.ts ./
COPY --from=build --chown=root:root /app/node_modules ./node_modules
COPY --from=build --chown=root:root /app/.next ./.next
# static files (self-hosted fonts for the public dashboard)
COPY --from=build --chown=root:root /app/public ./public
# the code is root-owned and read-only for the runtime user; only the Next cache is writable
RUN mkdir -p /app/.next/cache && chown node:node /app/.next/cache
USER node
EXPOSE 3000
CMD ["node", "server.mjs"]

# ---- development (default target) ------------------------------------------------------------
FROM node:22-alpine AS dev
WORKDIR /app
# the unprivileged `node` user (uid 1000) owns the app dir and runs the dev server
RUN mkdir -p /app/.next /app/node_modules && chown node:node /app /app/.next /app/node_modules
USER node
COPY --chown=node:node package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY --chown=node:node . .
ENV NEXT_TELEMETRY_DISABLED=1
EXPOSE 3000
CMD ["node", "server.mjs"]
