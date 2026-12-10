"""Génération d'image du rêve, avec cascade de fournisseurs.

1. Hugging Face Inference Providers (FLUX.1-schnell, rapide et peu coûteux) ;
2. Pollinations (gratuit, sans clé) en secours ;
3. image abstraite générée localement avec Pillow (jamais d'échec visible).

Toutes les images sont redimensionnées et converties en WebP pour réduire
leur poids (stockage en base, temps de chargement).
"""

import io
import logging
import math
import random
import time
from dataclasses import dataclass
from urllib.parse import quote

from PIL import Image, ImageDraw, ImageFilter

from ..emotions import DEFAULT_EMOTION, EMOTIONS
from .http import ApiError, CallRecord, CallRecorder, request_with_retry

logger = logging.getLogger("dreams.images")


@dataclass
class GeneratedImage:
    """Image prête à être stockée.

    Attributes:
        data: Octets de l'image WebP.
        mime: Type MIME.
        source: Fournisseur (``huggingface``, ``pollinations``, ``local``).
    """

    data: bytes
    mime: str
    source: str


def optimize(raw: bytes | Image.Image, max_size: int = 768, quality: int = 80) -> bytes:
    """Redimensionne et convertit une image en WebP.

    Args:
        raw: Octets d'image ou objet PIL.
        max_size: Taille maximale du plus grand côté, en pixels.
        quality: Qualité WebP (0-100).

    Returns:
        Les octets WebP.

    Raises:
        ApiError: Si les données ne sont pas une image valide.
    """
    try:
        image = raw if isinstance(raw, Image.Image) else Image.open(io.BytesIO(raw))
        image = image.convert("RGB")
    except Exception as exc:  # noqa: BLE001 - Pillow lève des types variés
        raise ApiError("image", f"image invalide: {exc}") from exc
    image.thumbnail((max_size, max_size))
    buffer = io.BytesIO()
    image.save(buffer, format="WEBP", quality=quality, method=4)
    return buffer.getvalue()


def _hex_to_rgb(color: str) -> tuple[int, int, int]:
    """Convertit ``#rrggbb`` en tuple RGB.

    Args:
        color: Couleur hexadécimale.

    Returns:
        Le tuple ``(r, g, b)``.
    """
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)


def local_placeholder(emotion: str, seed: int = 0, size: int = 512) -> GeneratedImage:
    """Génère localement une image abstraite aux couleurs de l'émotion.

    Args:
        emotion: Code de l'émotion dominante.
        seed: Graine (ex. identifiant du rêve) pour une image stable.
        size: Taille du carré en pixels.

    Returns:
        Une image WebP générée sans appel réseau.
    """
    meta = EMOTIONS.get(emotion, EMOTIONS[DEFAULT_EMOTION])
    base = _hex_to_rgb(meta.color)
    rng = random.Random(seed)
    image = Image.new("RGB", (size, size), (12, 10, 30))
    draw = ImageDraw.Draw(image)
    for y in range(size):
        t = y / size
        draw.line([(0, y), (size, y)], fill=tuple(int(c * (0.25 + 0.5 * t)) for c in base))
    for _ in range(14):
        radius = rng.randint(size // 12, size // 3)
        cx, cy = rng.randint(0, size), rng.randint(0, size)
        glow = tuple(min(255, int(c * 1.3) + 30) for c in base)
        draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=glow)
    image = image.filter(ImageFilter.GaussianBlur(radius=size / 14))
    draw = ImageDraw.Draw(image)
    for _ in range(60):
        x, y = rng.randint(0, size), rng.randint(0, size // 2)
        r = max(1, int(math.sqrt(rng.random()) * 2))
        draw.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 240))
    return GeneratedImage(optimize(image, max_size=size), "image/webp", "local")


def hf_generate(
    prompt: str,
    *,
    token: str,
    model: str,
    provider: str = "auto",
    timeout: float = 60,
    recorder: CallRecorder | None = None,
) -> bytes:
    """Génère une image via les Inference Providers de Hugging Face.

    Args:
        prompt: Prompt en anglais.
        token: Jeton Hugging Face (permission « Inference Providers »).
        model: Identifiant du modèle (ex. ``black-forest-labs/FLUX.1-schnell``).
        provider: Fournisseur HF (``auto`` laisse le routeur choisir).
        timeout: Timeout en secondes.
        recorder: Callback de monitoring.

    Returns:
        Les octets de l'image brute.

    Raises:
        ApiError: Si le jeton manque ou si l'appel échoue.
    """
    if not token:
        raise ApiError("huggingface", "HF_TOKEN manquant")
    from huggingface_hub import InferenceClient  # import paresseux : dépendance lourde

    start = time.perf_counter()
    try:
        client = InferenceClient(provider=provider, api_key=token, timeout=timeout)
        image = client.text_to_image(prompt, model=model)
    except Exception as exc:  # noqa: BLE001 - le SDK lève des erreurs hétérogènes
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if recorder:
            recorder(
                CallRecord(
                    "huggingface",
                    "image",
                    False,
                    status,
                    int((time.perf_counter() - start) * 1000),
                    1,
                    str(exc)[:300],
                )
            )
        raise ApiError("huggingface", str(exc)[:300], status) from exc
    if recorder:
        recorder(
            CallRecord(
                "huggingface", "image", True, 200, int((time.perf_counter() - start) * 1000), 1
            )
        )
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def pollinations_generate(
    prompt: str, *, seed: int = 0, timeout: float = 60, recorder: CallRecorder | None = None
) -> bytes:
    """Génère une image via le service gratuit Pollinations.

    Args:
        prompt: Prompt en anglais.
        seed: Graine pour la reproductibilité.
        timeout: Timeout en secondes.
        recorder: Callback de monitoring.

    Returns:
        Les octets de l'image.

    Raises:
        ApiError: Si l'appel échoue ou ne renvoie pas une image.
    """
    url = f"https://image.pollinations.ai/prompt/{quote(prompt[:500])}"
    response = request_with_retry(
        "GET",
        url,
        provider="pollinations",
        operation="image",
        timeout=timeout,
        max_retries=1,
        recorder=recorder,
        params={"width": 768, "height": 768, "seed": seed, "nologo": "true"},
    )
    if not response.headers.get("Content-Type", "").startswith("image/"):
        raise ApiError("pollinations", "la réponse n'est pas une image")
    return response.content


def generate(
    prompt: str,
    emotion: str,
    *,
    seed: int = 0,
    hf_token: str = "",
    hf_model: str = "black-forest-labs/FLUX.1-schnell",
    hf_provider: str = "auto",
    use_paid: bool = True,
    use_pollinations: bool = True,
    timeout: float = 60,
    max_size: int = 768,
    recorder: CallRecorder | None = None,
) -> GeneratedImage:
    """Génère l'image d'un rêve en parcourant la cascade de fournisseurs.

    Args:
        prompt: Prompt en anglais.
        emotion: Émotion dominante (pour l'image locale de secours).
        seed: Graine de génération.
        hf_token: Jeton Hugging Face.
        hf_model: Modèle Hugging Face.
        hf_provider: Fournisseur Hugging Face.
        use_paid: ``False`` si le garde-fou budgétaire est déclenché.
        use_pollinations: Active le secours Pollinations.
        timeout: Timeout par fournisseur.
        max_size: Taille maximale de l'image finale.
        recorder: Callback de monitoring.

    Returns:
        Une image, toujours (au pire générée localement).
    """
    attempts = []
    if use_paid and hf_token:
        attempts.append(
            (
                "huggingface",
                lambda: hf_generate(
                    prompt,
                    token=hf_token,
                    model=hf_model,
                    provider=hf_provider,
                    timeout=timeout,
                    recorder=recorder,
                ),
            )
        )
    if use_pollinations:
        attempts.append(
            (
                "pollinations",
                lambda: pollinations_generate(
                    prompt, seed=seed, timeout=timeout, recorder=recorder
                ),
            )
        )
    for source, call in attempts:
        try:
            return GeneratedImage(optimize(call(), max_size=max_size), "image/webp", source)
        except ApiError as exc:
            logger.warning(
                "image_fallback : %s indisponible (%s), passage au secours suivant",
                source,
                exc,
                extra={"event": "fallback", "source": source, "error": str(exc)},
            )
    return local_placeholder(emotion, seed=seed)
