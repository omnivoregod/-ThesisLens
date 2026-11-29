import requests
import pytest

from thesislens.client import (
    BusinessRateLimitError,
    BusinessError,
    FuyaoClient,
    HttpStatusError,
    MissingApiKey,
    RateLimitError,
    ResponseFormatError,
    TransportError,
)


class FakeResponse:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, *, params, headers, timeout):
        self.calls.append({"url": url, "params": params, "headers": headers, "timeout": timeout})
        value = self.responses.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


def envelope(data=None, code=0, message="success", request_id="r-123"):
    return {"code": code, "message": message, "request_id": request_id, "data": data}


def test_missing_key_fails_before_network_call():
    session = FakeSession([])
    client = FuyaoClient(api_key="", session=session)
    with pytest.raises(MissingApiKey):
        client.get("/api/meta/tickers/search", {"q": "贵州茅台"})
    assert session.calls == []
    assert client.last_request["request_id"] is None
    assert client.last_request["params"] == {"q": "贵州茅台"}


def test_business_error_preserves_code_and_request_id():
    client = FuyaoClient(api_key="secret-key", session=FakeSession([FakeResponse(body=envelope(code=2003, message="forbidden secret-key"))]))
    with pytest.raises(BusinessError) as err:
        client.get("/api/meta/tickers/search", {"q": "x"})
    assert err.value.code == 2003
    assert err.value.request_id == "r-123"
    assert "secret-key" not in str(err.value)


def test_http_errors_and_rate_limit_are_distinct():
    client = FuyaoClient(api_key="test", session=FakeSession([FakeResponse(status=503, body=envelope())]), max_retries=0)
    with pytest.raises(HttpStatusError) as err:
        client.get("/api/test", {})
    assert err.value.status_code == 503

    client = FuyaoClient(api_key="test", session=FakeSession([FakeResponse(status=429, body=envelope())]), max_retries=1)
    with pytest.raises(RateLimitError):
        client.get("/api/test", {})
    assert len(client.session.calls) == 1


def test_invalid_envelope_is_not_accepted():
    client = FuyaoClient(api_key="test", session=FakeSession([FakeResponse(body={"data": []})]))
    with pytest.raises(ResponseFormatError):
        client.get("/api/test", {})


def test_empty_array_and_null_fields_are_preserved():
    client = FuyaoClient(api_key="test", session=FakeSession([FakeResponse(body=envelope({"item": [{"x": None}]}))]))
    result = client.get("/api/test", {})
    assert result.data["item"] == [{"x": None}]
    assert result.data["item"][0]["x"] is None

    client = FuyaoClient(api_key="test", session=FakeSession([FakeResponse(body=envelope({"item": []}))]))
    result = client.get("/api/test", {})
    assert result.data["item"] == []
    assert result.is_empty is True

    client = FuyaoClient(api_key="test", session=FakeSession([FakeResponse(body=envelope({"item": [{"thscode": "600519.SH", "item": []}]}))]))
    assert client.get("/api/test", {}).is_empty is True

    client = FuyaoClient(api_key="test", session=FakeSession([FakeResponse(body=envelope({"abilities": []}))]))
    assert client.get("/api/test", {}).is_empty is True


def test_timeout_retries_once_only(monkeypatch):
    monkeypatch.setattr("thesislens.client.time.sleep", lambda _: None)
    session = FakeSession([requests.Timeout("first"), requests.Timeout("second")])
    client = FuyaoClient(api_key="test", session=session, max_retries=10)
    with pytest.raises(TransportError):
        client.get("/api/test", {})
    assert len(session.calls) == 2


def test_business_error_with_nonzero_code_never_returns_data():
    client = FuyaoClient(api_key="test", session=FakeSession([FakeResponse(body=envelope({"item": []}, code=1002, message="bad input"))]))
    with pytest.raises(BusinessError) as err:
        client.get("/api/test", {})
    assert err.value.code == 1002


def test_business_rate_limit_error_does_not_return_data():
    client = FuyaoClient(api_key="test", session=FakeSession([FakeResponse(body=envelope({"item": []}, code=4001, message="rate limited"))]))
    with pytest.raises(BusinessRateLimitError) as err:
        client.get("/api/test", {})
    assert err.value.code == 4001
