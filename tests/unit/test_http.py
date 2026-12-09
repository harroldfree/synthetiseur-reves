"""Tests de la couche HTTP résiliente (retries, quotas, traçage)."""

from unittest.mock import MagicMock

import pytest
import requests

from dreams.services.http import ApiError, QuotaExceededError, request_with_retry


def _response(status, text="", headers=None):
    resp = MagicMock()
    resp.status_code = status
    resp.ok = 200 <= status < 300
    resp.text = text
    resp.headers = headers or {}
    return resp


def _call(session, **kwargs):
    records = []
    sleeps = []
    params = {
        "provider": "test",
        "operation": "op",
        "timeout": 1,
        "max_retries": 2,
        "recorder": records.append,
        "sleep": sleeps.append,
        "session": session,
    }
    params.update(kwargs)
    return records, sleeps, params


def test_success_first_try():
    session = MagicMock()
    session.request.return_value = _response(200)
    records, sleeps, params = _call(session)
    response = request_with_retry("GET", "http://x", **params)
    assert response.status_code == 200
    assert records[0].success and records[0].attempts == 1
    assert sleeps == []


def test_retries_on_503_then_succeeds():
    session = MagicMock()
    session.request.side_effect = [_response(503), _response(200)]
    records, sleeps, params = _call(session)
    request_with_retry("GET", "http://x", **params)
    assert session.request.call_count == 2
    assert len(sleeps) == 1
    assert records[0].attempts == 2


def test_retry_after_header_is_respected():
    session = MagicMock()
    session.request.side_effect = [_response(503, headers={"Retry-After": "3"}), _response(200)]
    _, sleeps, params = _call(session)
    request_with_retry("GET", "http://x", **params)
    assert sleeps == [3.0]


def test_timeout_then_success():
    session = MagicMock()
    session.request.side_effect = [requests.Timeout(), _response(200)]
    records, _, params = _call(session)
    request_with_retry("GET", "http://x", **params)
    assert records[0].success


def test_client_error_is_not_retried():
    session = MagicMock()
    session.request.return_value = _response(400, "bad request")
    records, sleeps, params = _call(session)
    with pytest.raises(ApiError) as exc:
        request_with_retry("GET", "http://x", **params)
    assert session.request.call_count == 1
    assert exc.value.status_code == 400
    assert not records[0].success
    assert sleeps == []


def test_quota_error_after_retries():
    session = MagicMock()
    session.request.return_value = _response(429, "rate limit")
    records, sleeps, params = _call(session)
    with pytest.raises(QuotaExceededError):
        request_with_retry("GET", "http://x", **params)
    assert session.request.call_count == 3
    assert len(sleeps) == 2
    assert records[0].attempts == 3


def test_connection_error_exhausts_retries():
    session = MagicMock()
    session.request.side_effect = requests.ConnectionError("down")
    _, _, params = _call(session, max_retries=1)
    with pytest.raises(ApiError):
        request_with_retry("GET", "http://x", **params)
    assert session.request.call_count == 2
