"""Small REST client following the published Hithink Finance contract."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import requests
from dotenv import dotenv_values


BASE_URL = "https://fuyao.aicubes.cn"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
TRANSIENT_HTTP_STATUSES = {502, 503, 504}


class FuyaoError(RuntimeError):
    """Base class for sanitized API errors."""


class MissingApiKey(FuyaoError):
    pass


class TransportError(FuyaoError):
    pass


class HttpStatusError(FuyaoError):
    def __init__(self, status_code: int, request_id: str | None = None):
        self.status_code = status_code
        self.request_id = request_id
        super().__init__(f"HTTP status {status_code}; request_id={request_id or 'unavailable'}")


class RateLimitError(HttpStatusError):
    def __init__(self, status_code: int, request_id: str | None = None, retry_after: str | None = None):
        self.retry_after = retry_after
        super().__init__(status_code, request_id)


class ResponseFormatError(FuyaoError):
    pass


class BusinessError(FuyaoError):
    def __init__(self, code: int | str | None, message: str, request_id: str | None):
        self.code = code
        self.message = message
        self.request_id = request_id
        super().__init__(f"API business error code={code}; request_id={request_id or 'unavailable'}; message={message[:200]}")


class BusinessRateLimitError(BusinessError):
    """Rate limiting returned inside the HTTP 200 business envelope (code=4001)."""


@dataclass(frozen=True)
class ApiResult:
    endpoint: str
    params: dict[str, Any]
    request_id: str | None
    message: str
    data: Any
    observed_at: str
    elapsed_ms: int
    http_status: int

    @property
    def is_empty(self) -> bool:
        """Detect empty result containers without changing nulls or numeric zeros."""
        if self.data is None or self.data == [] or self.data == {}:
            return True
        if isinstance(self.data, dict):
            for collection_name in ("item", "items", "abilities"):
                collection = self.data.get(collection_name)
                if isinstance(collection, list):
                    if not collection:
                        return True
                    if all(
                        isinstance(group, dict)
                        and isinstance(group.get("item"), list)
                        and not group["item"]
                        for group in collection
                    ):
                        return True
        return False


def _api_key() -> str | None:
    """Prefer the process environment; read a local ignored .env only as fallback."""
    key = os.getenv("HITHINK_FINANCE_API_KEY")
    if key:
        return key
    local_env = PROJECT_ROOT / ".env"
    if local_env.is_file():
        return dotenv_values(local_env).get("HITHINK_FINANCE_API_KEY") or None
    return None


def _safe_params(params: Mapping[str, Any]) -> dict[str, Any]:
    safe: dict[str, Any] = {}
    for key, value in params.items():
        if any(part in key.lower() for part in ("key", "token", "password", "secret", "authorization")):
            safe[key] = "[REDACTED]"
        elif isinstance(value, (str, int, float, bool)) or value is None:
            safe[key] = value
        else:
            safe[key] = "[OMITTED]"
    return safe


class FuyaoClient:
    """Synchronous GET-only client with short timeouts and bounded retry."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = BASE_URL,
        timeout: tuple[float, float] = (3.05, 7.0),
        max_retries: int = 1,
        session: requests.Session | None = None,
    ) -> None:
        self._api_key = api_key if api_key is not None else _api_key()
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max(0, min(int(max_retries), 1))
        self.session = session or requests.Session()

    @property
    def credential_configured(self) -> bool:
        """Expose presence only; never expose the credential value."""
        return bool(self._api_key)

    def get(self, endpoint: str, params: Mapping[str, Any]) -> ApiResult:
        if not endpoint.startswith("/") or ".." in endpoint:
            raise ValueError("endpoint must be a root-relative API path")

        safe = _safe_params(params)
        requested_at = datetime.now(timezone.utc).isoformat()
        self.last_request = {
            "source": self.base_url,
            "endpoint": endpoint,
            "params": safe,
            "requested_at_utc": requested_at,
            "request_id": None,
            "http_status": None,
        }
        if not self._api_key:
            raise MissingApiKey("HITHINK_FINANCE_API_KEY is not set (checked process environment and project .env)")

        url = f"{self.base_url}{endpoint}"
        headers = {"X-api-key": self._api_key, "Accept": "application/json"}
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            started = time.monotonic()
            try:
                response = self.session.get(url, params=dict(params), headers=headers, timeout=self.timeout)
            except (requests.Timeout, requests.ConnectionError) as exc:
                last_error = exc
                if attempt < self.max_retries:
                    time.sleep(0.5)
                    continue
                raise TransportError(f"network request failed ({type(exc).__name__})") from None

            request_id: str | None = None
            body: Any = None
            try:
                body = response.json()
                if isinstance(body, dict):
                    request_id = body.get("request_id")
            except (ValueError, requests.JSONDecodeError):
                body = None

            self.last_request.update({
                "request_id": request_id,
                "http_status": response.status_code,
                "elapsed_ms": round((time.monotonic() - started) * 1000),
            })

            if response.status_code == 429:
                retry_after = getattr(response, "headers", {}).get("Retry-After")
                self.last_request["retry_after"] = retry_after
                raise RateLimitError(429, request_id, retry_after)
            if response.status_code in TRANSIENT_HTTP_STATUSES and attempt < self.max_retries:
                time.sleep(0.5)
                continue
            if not 200 <= response.status_code < 300:
                raise HttpStatusError(response.status_code, request_id)
            if not isinstance(body, dict) or not {"code", "message", "request_id", "data"}.issubset(body):
                raise ResponseFormatError("response does not match the documented ApiResponse envelope")
            if body["code"] != 0:
                safe_message = str(body.get("message", ""))
                if self._api_key:
                    safe_message = safe_message.replace(self._api_key, "[REDACTED]")
                if str(body.get("code")) == "4001":
                    raise BusinessRateLimitError(body.get("code"), safe_message, request_id)
                raise BusinessError(body.get("code"), safe_message, request_id)

            elapsed_ms = round((time.monotonic() - started) * 1000)
            return ApiResult(
                endpoint=endpoint,
                params=safe,
                request_id=request_id,
                message=str(body.get("message", "")).replace(self._api_key, "[REDACTED]") if self._api_key else str(body.get("message", "")),
                data=body.get("data"),
                observed_at=datetime.now(timezone.utc).isoformat(),
                elapsed_ms=elapsed_ms,
                http_status=response.status_code,
            )

        raise TransportError(f"network request failed ({type(last_error).__name__ if last_error else 'unknown'})")

    def search_tickers(self, q: str, *, limit: int = 10, asset_type: str = "a-share") -> ApiResult:
        return self.get("/api/meta/tickers/search", {"q": q, "limit": limit, "asset_type": asset_type})

    def price_snapshot(self, thscodes: list[str]) -> ApiResult:
        return self.get("/api/a-share/prices/snapshot", {"thscodes": ",".join(thscodes)})

    def financial_statements(self, statement: str, thscodes: list[str], *, period: str = "quarterly", limit: int = 8) -> ApiResult:
        allowed = {"income-statements", "balance-sheets", "cash-flow-statements"}
        if statement not in allowed:
            raise ValueError(f"statement must be one of {sorted(allowed)}")
        return self.get(
            f"/api/a-share/financials/{statement}-batch",
            {"thscodes": ",".join(thscodes), "period": period, "limit": limit},
        )

    def financial_indicators(self, thscode: str, report: str) -> ApiResult:
        return self.get("/api/a-share/financials/indicators", {"thscode": thscode, "report": report})

    def historical_prices(self, thscode: str, start_ms: int, end_ms: int, *, interval: str = "1d", adjust: str = "forward") -> ApiResult:
        return self.get(
            "/api/a-share/prices/historical",
            {"thscode": thscode, "interval": interval, "start": start_ms, "end": end_ms, "adjust": adjust},
        )

    def valuation_snapshot(self, thscodes: list[str]) -> ApiResult:
        return self.get("/api/a-share/valuations/snapshot", {"thscodes": ",".join(thscodes)})

    def industry_boards(self, thscodes: list[str], *, board_type: str = "industry") -> ApiResult:
        return self.get(
            "/api/a-share-index/constituents/ths-index-list-by-stock",
            {"thscode": ",".join(thscodes), "type": board_type},
        )

    def news_flash_list(self, tag_id: int, seq: str = "0") -> ApiResult:
        return self.get("/api/news/flash/list", {"tag_id": tag_id, "seq": seq})

    def notice_detail(self, seq: str) -> ApiResult:
        return self.get("/api/news/notice/detail", {"seq": seq})
