"""Compress public interface assets only. Never buffer API or event responses."""

from starlette.datastructures import Headers
from starlette.middleware.gzip import GZipMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send


def accepts_gzip(value: str) -> bool:
    for entry in value.lower().split(","):
        encoding, _, options = entry.strip().partition(";")
        if encoding.strip() != "gzip":
            continue
        if not options:
            return True
        key, _, weight = options.partition("=")
        try:
            return key.strip() == "q" and 0 < float(weight) <= 1
        except ValueError:
            return False
    return False


class InterfaceCompression:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.compressed = GZipMiddleware(app, minimum_size=1024, compresslevel=5)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] == "http" and (
            path == "/" or (
                path.startswith("/static/") and path.endswith((".js", ".css", ".html", ".svg"))
            )
        ):
            headers = Headers(scope=scope)
            if "range" not in headers and accepts_gzip(headers.get("accept-encoding", "")):
                await self.compressed(scope, receive, send)
                return
        await self.app(scope, receive, send)
