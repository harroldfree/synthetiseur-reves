"""Tests du client Groq (appels HTTP simulés)."""

from unittest.mock import MagicMock, patch

import pytest

from dreams.services.groq import GroqClient
from dreams.services.http import ApiError


def _ok(payload):
    resp = MagicMock(status_code=200, ok=True, headers={})
    resp.json.return_value = payload
    return resp


def test_requires_api_key():
    with pytest.raises(ApiError):
        GroqClient("")


@patch("dreams.services.http.requests.request")
def test_transcribe_sends_model_and_language(mock_request):
    mock_request.return_value = _ok({"text": " Je volais. ", "duration": 4.2})
    client = GroqClient("key", stt_model="whisper-large-v3-turbo")
    result = client.transcribe(b"audio", "reve.webm")
    assert result.text == "Je volais."
    assert result.duration == 4.2
    kwargs = mock_request.call_args.kwargs
    assert kwargs["data"]["model"] == "whisper-large-v3-turbo"
    assert kwargs["data"]["language"] == "fr"
    assert kwargs["headers"]["Authorization"] == "Bearer key"
    assert mock_request.call_args.args[1].endswith("/audio/transcriptions")


@patch("dreams.services.http.requests.request")
def test_transcribe_empty_text_raises(mock_request):
    mock_request.return_value = _ok({"text": "  "})
    with pytest.raises(ApiError):
        GroqClient("key").transcribe(b"audio", "reve.webm")


@patch("dreams.services.http.requests.request")
def test_chat_json_parses_content(mock_request):
    mock_request.return_value = _ok({"choices": [{"message": {"content": '{"title": "Vol"}'}}]})
    data = GroqClient("key").chat_json("sys", "user")
    assert data == {"title": "Vol"}
    body = mock_request.call_args.kwargs["json"]
    assert body["response_format"] == {"type": "json_object"}
    assert body["reasoning_effort"] == "low"
    assert body["max_tokens"] == 1500


@patch("dreams.services.http.requests.request")
def test_chat_json_without_reasoning_effort(mock_request):
    mock_request.return_value = _ok({"choices": [{"message": {"content": "{}"}}]})
    GroqClient("key", reasoning_effort="").chat_json("sys", "user")
    assert "reasoning_effort" not in mock_request.call_args.kwargs["json"]


@patch("dreams.services.http.requests.request")
def test_chat_json_invalid_json_raises(mock_request):
    mock_request.return_value = _ok({"choices": [{"message": {"content": "pas du json"}}]})
    with pytest.raises(ApiError):
        GroqClient("key").chat_json("sys", "user")


@patch("dreams.services.http.requests.request")
def test_chat_json_non_object_raises(mock_request):
    mock_request.return_value = _ok({"choices": [{"message": {"content": "[1, 2]"}}]})
    with pytest.raises(ApiError):
        GroqClient("key").chat_json("sys", "user")
