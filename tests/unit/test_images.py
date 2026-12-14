"""Tests de la génération d'images (cascade de fournisseurs)."""

import io
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from dreams.services import images
from dreams.services.http import ApiError


def _png_bytes(size=(1024, 1024)):
    buffer = io.BytesIO()
    Image.new("RGB", size, (10, 20, 30)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_optimize_converts_to_webp_and_resizes():
    data = images.optimize(_png_bytes(), max_size=256)
    image = Image.open(io.BytesIO(data))
    assert image.format == "WEBP"
    assert max(image.size) == 256


def test_optimize_rejects_invalid_data():
    with pytest.raises(ApiError):
        images.optimize(b"not an image")


def test_local_placeholder_is_deterministic():
    first = images.local_placeholder("peur", seed=42, size=128)
    second = images.local_placeholder("peur", seed=42, size=128)
    assert first.data == second.data
    assert first.source == "local"
    assert first.mime == "image/webp"


def test_generate_uses_huggingface_first():
    with patch.object(images, "hf_generate", return_value=_png_bytes()) as hf:
        result = images.generate("prompt", "joie", hf_token="tok", use_pollinations=False)
    assert result.source == "huggingface"
    hf.assert_called_once()


def test_generate_falls_back_to_pollinations():
    with (
        patch.object(images, "hf_generate", side_effect=ApiError("huggingface", "402")),
        patch.object(images, "pollinations_generate", return_value=_png_bytes()),
    ):
        result = images.generate("prompt", "joie", hf_token="tok")
    assert result.source == "pollinations"


def test_generate_falls_back_to_local_image():
    with (
        patch.object(images, "hf_generate", side_effect=ApiError("huggingface", "down")),
        patch.object(images, "pollinations_generate", side_effect=ApiError("pollinations", "x")),
    ):
        result = images.generate("prompt", "tristesse", hf_token="tok")
    assert result.source == "local"


def test_generate_skips_paid_provider_when_budget_exceeded():
    with patch.object(images, "hf_generate") as hf:
        result = images.generate(
            "prompt", "joie", hf_token="tok", use_paid=False, use_pollinations=False
        )
    hf.assert_not_called()
    assert result.source == "local"


def test_hf_generate_requires_token():
    with pytest.raises(ApiError):
        images.hf_generate("prompt", token="", model="m")


@patch("dreams.services.http.requests.request")
def test_pollinations_rejects_non_image(mock_request):
    mock_request.return_value = MagicMock(
        status_code=200, ok=True, headers={"Content-Type": "text/html"}
    )
    with pytest.raises(ApiError):
        images.pollinations_generate("prompt")


@patch("dreams.services.http.requests.request")
def test_pollinations_returns_bytes(mock_request):
    mock_request.return_value = MagicMock(
        status_code=200, ok=True, headers={"Content-Type": "image/jpeg"}, content=b"img"
    )
    assert images.pollinations_generate("a dream") == b"img"
