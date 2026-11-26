#!/bin/sh
# Runs INSIDE the frontend container (as root, see scripts/security-checks.sh) after a production build.
# - maps the build-time BACKEND_URL host name to 127.0.0.1 and starts a stub JSON "backend" there, so the
#   /api/* rewrite proxy is exercised for real;
# - starts `next start` and runs the black-box header/asset checks.
set -u
HOST="${SENTINEL_BACKEND_HOST:?}"
echo "127.0.0.1 $HOST" >> /etc/hosts
node -e "require('http').createServer((q,r)=>{r.setHeader('content-type','application/json');r.end(JSON.stringify({status:'ok',xff:q.headers['x-forwarded-for']??null}))}).listen(8999)" &
stub=$!
# the production entry point (server.mjs = next + X-Forwarded-For handling), as in docker-compose.prod.yml
PORT=3999 NODE_ENV=production node server.mjs >/tmp/next.log 2>&1 &
pid=$!
for i in $(seq 1 40); do
  node -e "fetch('http://localhost:3999/robots.txt').then(()=>process.exit(0)).catch(()=>process.exit(1))" && break
  sleep 1
done
node scripts/security-check-served.mjs http://localhost:3999
rc=$?
kill $pid $stub 2>/dev/null
# `next start` ran as root and wrote caches into .next: hand the directory back to the unprivileged user
chown -R node:node /app/.next 2>/dev/null
exit $rc
