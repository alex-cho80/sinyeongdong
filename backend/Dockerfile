# Base image pinned by tag. For production builds also pin the digest, e.g.
#   FROM python:3.12-slim@sha256:<digest>   (docker buildx imagetools inspect python:3.12-slim)
# Build arg INSTALL_DEV=1 (default, dev/test compose) installs pytest; the production
# override builds with INSTALL_DEV=0.
FROM python:3.12-slim
ARG INSTALL_DEV=1
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    FORWARDED_ALLOW_IPS=127.0.0.1
COPY pyproject.toml ./
RUN mkdir -p app && touch app/__init__.py \
    && if [ "$INSTALL_DEV" = "1" ]; then pip install --no-cache-dir -e ".[dev]"; \
       else pip install --no-cache-dir -e .; fi
COPY . .
# Unprivileged runtime user (uid 10001); the code stays root-owned and read-only to it.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
USER app
EXPOSE 8000
# --proxy-headers + --forwarded-allow-ips: only the Next proxy (FORWARDED_ALLOW_IPS, never "*")
# may set the client address through X-Forwarded-For (public rate limit, login lockout, audit IP).
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips \"$FORWARDED_ALLOW_IPS\""]
