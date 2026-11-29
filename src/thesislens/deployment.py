"""Bound public requests and assign private browser history owners."""

import hashlib
import os
import re
import secrets
import time
from collections import deque
from http.cookies import SimpleCookie
from threading import Lock
from urllib.parse import urlsplit

from starlette.exceptions import HTTPException
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse


COOKIE = "thesislens_visitor"
VISITOR_WINDOW = 600
VISITOR_LIMIT = 8
GLOBAL_WINDOW = 86400
GLOBAL_LIMIT = 80
MAX_ACTIVE = 2
PLAN_BYTES = 16 * 1024
PUBLIC_RESEARCH_BYTES = 128 * 1024
LOCAL = {"127.0.0.1", "::1", "localhost"}


def public_mode():
    return os.getenv("THESISLENS_PUBLIC", "").strip().lower() in {"1", "true", "yes", "on"}


def local_direct(connection):
    return bool(not public_mode() and connection.client and connection.client.host in LOCAL
                and connection.url.hostname in LOCAL and not any(h in connection.headers for h in (
                    "forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto"))
                and connection.headers.get("sec-fetch-site", "same-origin") in ("same-origin", "none"))


class DeploymentGuard:
    def __init__(self, app, *, max_pdf_bytes):
        self.app = app
        self.max_pdf_bytes = max_pdf_bytes
        self.lock = Lock()
        self.visitors = {}
        self.total = deque()
        self.active = 0

    def reserve(self, owner):
        now = time.monotonic()
        with self.lock:
            while self.total and self.total[0] <= now - GLOBAL_WINDOW:
                self.total.popleft()
            self.visitors = {k: v for k, v in self.visitors.items() if v[-1] > now - VISITOR_WINDOW}
            seen = self.visitors.get(owner, deque())
            while seen and seen[0] <= now - VISITOR_WINDOW:
                seen.popleft()
            if self.active >= MAX_ACTIVE:
                return ("研究服务繁忙，请稍后重试。", 15)
            if len(seen) >= VISITOR_LIMIT:
                return ("本浏览器的研究请求过于频繁，请稍后重试。", max(1, int(seen[0] + VISITOR_WINDOW - now) + 1))
            if len(self.total) >= GLOBAL_LIMIT:
                return ("公开演示暂时达到研究请求额度。", max(1, int(self.total[0] + GLOBAL_WINDOW - now) + 1))
            seen.append(now)
            self.visitors[owner] = seen
            self.total.append(now)
            self.active += 1
            return None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        connection = HTTPConnection(scope)
        path = scope["path"]
        api = path.startswith("/api/")
        session_path = api or path == "/"
        local = local_direct(connection)
        scope.setdefault("state", {})["local_direct"] = local
        cookie_header = None
        if local:
            owner = "local"
        elif session_path:
            token = connection.cookies.get(COOKIE, "")
            if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
                token = secrets.token_urlsafe(32)
                cookie = SimpleCookie()
                cookie[COOKIE] = token
                cookie[COOKIE]["path"] = "/"
                cookie[COOKIE]["httponly"] = True
                cookie[COOKIE]["samesite"] = "Strict"
                cookie[COOKIE]["secure"] = public_mode() or connection.url.scheme == "https"
                cookie_header = cookie[COOKIE].OutputString().encode("ascii")
            owner = hashlib.sha256(token.encode("ascii")).hexdigest()
        else:
            owner = None
        scope["state"]["research_owner"] = owner

        async def guarded_send(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                if session_path:
                    headers = [(k, v) for k, v in headers if k != b"cache-control"]
                    headers.append((b"cache-control", b"private, no-store"))
                if cookie_header:
                    headers.append((b"set-cookie", cookie_header))
                headers.extend([(b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"no-referrer")])
                if path == "/":
                    headers.append((b"content-security-policy", b"default-src 'self'; object-src 'none'; base-uri 'none'; "
                                    b"frame-ancestors 'none'; form-action 'self'; style-src 'self' 'unsafe-inline'"))
                message = {**message, "headers": headers}
            await send(message)

        async def reject(code, detail, headers=None):
            await JSONResponse({"detail": detail}, status_code=code, headers=headers)(scope, receive, guarded_send)

        post = api and scope["method"] == "POST"
        if post:
            origin = connection.headers.get("origin")
            try:
                mismatch = origin and (urlsplit(origin).scheme not in ("https", "http") or urlsplit(origin).netloc != connection.url.netloc)
            except ValueError:
                mismatch = True
            if mismatch or connection.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
                return await reject(403, "该操作仅接受同站页面请求。")

        limited = post and path in ("/api/plan", "/api/research")
        size_limit = PLAN_BYTES if path == "/api/plan" else PUBLIC_RESEARCH_BYTES + (self.max_pdf_bytes if local else 0)
        seen_bytes = 0
        if limited:
            length = connection.headers.get("content-length")
            if length is not None:
                if not length.isascii() or not length.isdecimal() or len(length) > 12:
                    return await reject(400, "请求长度无效。")
                if int(length) > size_limit:
                    return await reject(413, "请求体超过允许大小。")
            if not local and (failure := self.reserve(owner)):
                detail, retry = failure
                return await reject(429, detail, {"Retry-After": str(retry)})

        async def guarded_receive():
            nonlocal seen_bytes
            message = await receive()
            if message["type"] == "http.request":
                seen_bytes += len(message.get("body", b""))
                if seen_bytes > size_limit:
                    raise HTTPException(413, "请求体超过允许大小。")
            return message

        try:
            await self.app(scope, guarded_receive if limited else receive, guarded_send)
        finally:
            if limited and not local:
                with self.lock:
                    self.active -= 1
