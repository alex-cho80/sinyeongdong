FROM node:22-alpine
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
