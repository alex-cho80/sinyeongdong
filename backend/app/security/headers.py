"""Security response headers for every API response (pure ASGI, streaming-safe).

Existing headers are never overridden (exports set their own Cache-Control/nosniff;
the public summary is intentionally cacheable). Private areas are never cached by
browsers or proxies.
"""
PRIVATE_PREFIXES = ("/api/admin", "/api/super", "/api/auth")
DOC_PATHS = {"/docs", "/redoc", "/docs/oauth2-redirect"}

STATIC = {
    b"x-content-type-options": b"nosniff",
    b"x-frame-options": b"DENY",
    b"referrer-policy": b"no-referrer",
    # An API response is data: never render it as a document, never frame it.
    b"content-security-policy": b"default-src 'none'; frame-ancestors 'none'",
    b"permissions-policy": b"camera=(), microphone=(), geolocation=()",
}


class SecurityHeaders:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        private = scope["path"].startswith(PRIVATE_PREFIXES)
        doc_page = scope["path"] in DOC_PATHS  # dev-only Swagger UI needs its own CSP

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {k.lower() for k, _ in headers}
                for k, v in STATIC.items():
                    if k not in present and not (doc_page and k == b"content-security-policy"):
                        headers.append((k, v))
                if private and b"cache-control" not in present:
                    headers.append((b"cache-control", b"no-store"))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_wrapper)
