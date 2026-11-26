"""Transport-level request size guard for the upload endpoint.

Starlette spools multipart bodies before the handler runs, so the handler's
chunked 5 MB check alone would still let a client stream an arbitrarily large
body. This ASGI middleware counts the bytes actually received (Content-Length
is only a hint) and answers 413 as soon as the budget is exceeded.
"""
from fastapi.responses import JSONResponse


class _TooLarge(BaseException):  # not Exception: FastAPI turns those into 400
    pass


class UploadSizeLimit:
    def __init__(
        self, app, path: str, max_body: int, message: str = "file too large (max 5 MB)"
    ):
        self.app = app
        self.path = path
        self.max_body = max_body
        self.message = message

    async def _reject(self, scope, receive, send):
        await JSONResponse({"detail": self.message}, status_code=413)(scope, receive, send)

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] != "http" or scope["method"] != "POST"
            or scope["path"].rstrip("/") != self.path
        ):
            await self.app(scope, receive, send)
            return
        length = dict(scope["headers"]).get(b"content-length")
        if length and length.isdigit() and int(length) > self.max_body:
            await self._reject(scope, receive, send)
            return
        total = 0
        started = False

        async def limited_receive():
            nonlocal total
            msg = await receive()
            if msg["type"] == "http.request":
                total += len(msg.get("body", b""))
                if total > self.max_body:
                    raise _TooLarge
            return msg

        async def tracking_send(msg):
            nonlocal started
            if msg["type"] == "http.response.start":
                started = True
            await send(msg)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _TooLarge:
            if not started:
                await self._reject(scope, receive, send)
