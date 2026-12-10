"""Tests des vues transverses et de l'observabilité (logs, identifiant de requête)."""

import asyncio
import json
import logging

from django.http import HttpResponse
from django.test import RequestFactory

from core.logging import JsonFormatter
from core.middleware import RequestLogMiddleware


def test_home_public(client, db):
    response = client.get("/")
    assert response.status_code == 200
    content = response.content.decode()
    assert "Racontez votre rêve" in content
    assert "Commencer gratuitement" in content
    assert "Vos enregistrements audio ne sont jamais conservés." in content
    assert "HETIC" not in content


def test_home_redirects_authenticated(auth_client):
    response = auth_client.get("/")
    assert response.status_code == 302
    assert response.url == "/reves/"


def test_custom_404(client, db):
    response = client.get("/page-inexistante/")
    assert response.status_code == 404


def test_healthz(client, db):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "up"}


def test_healthz_database_down(client, db):
    from unittest.mock import patch

    with patch("core.views.connection.cursor", side_effect=RuntimeError("db down")):
        response = client.get("/healthz")
    assert response.status_code == 503
    assert response.json()["database"] == "down"


def test_request_id_and_server_timing_headers(client, db):
    response = client.get("/", HTTP_X_REQUEST_ID="abc123")
    assert response["X-Request-ID"] == "abc123"
    assert response["Server-Timing"].startswith("app;dur=")


def test_unsafe_request_id_is_replaced(client, db):
    response = client.get("/", HTTP_X_REQUEST_ID="bad id\ninjected")
    assert response["X-Request-ID"] != "bad id\ninjected"
    assert len(response["X-Request-ID"]) == 12


def test_request_is_logged_with_duration(client, db, caplog):
    with caplog.at_level(logging.INFO, logger="core.requests"):
        client.get("/", HTTP_X_REQUEST_ID="req42")
    record = next(r for r in caplog.records if r.msg == "http_request")
    assert record.request_id == "req42"
    assert record.status == 200
    assert record.duration_ms >= 0


def test_healthz_is_not_logged(client, db, caplog):
    with caplog.at_level(logging.INFO, logger="core.requests"):
        client.get("/healthz")
    assert not [r for r in caplog.records if r.msg == "http_request"]


def test_json_formatter_includes_extra_fields():
    record = logging.makeLogRecord({"msg": "hello", "levelname": "INFO", "event": "api_call"})
    payload = json.loads(JsonFormatter().format(record))
    assert payload["msg"] == "hello"
    assert payload["event"] == "api_call"
    assert payload["request_id"] == "-"
    assert "ts" in payload


def test_json_formatter_includes_exception():
    try:
        raise ValueError("boom")
    except ValueError:
        import sys

        record = logging.makeLogRecord({"msg": "crash", "exc_info": sys.exc_info()})
    payload = json.loads(JsonFormatter().format(record))
    assert "ValueError: boom" in payload["exc"]


def test_request_log_middleware_async_mode():
    async def view(request):
        return HttpResponse("ok")

    middleware = RequestLogMiddleware(view)
    response = asyncio.run(middleware(RequestFactory().get("/x")))
    assert response["X-Request-ID"]
    assert response["Server-Timing"].startswith("app;dur=")
