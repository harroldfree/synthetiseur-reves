"""Client Groq : transcription Whisper et LLM (API compatible OpenAI).

On appelle l'API REST directement plutôt que via le SDK pour garder la
maîtrise des timeouts, des retries et du traçage.
"""

import json
from dataclasses import dataclass

from .http import ApiError, CallRecorder, request_with_retry

PROVIDER = "groq"


@dataclass
class Transcription:
    """Résultat d'une transcription.

    Attributes:
        text: Texte transcrit.
        duration: Durée de l'audio en secondes (si fournie par l'API).
        language: Langue détectée.
    """

    text: str
    duration: float | None = None
    language: str | None = None


class GroqClient:
    """Client minimal pour les endpoints Groq utilisés par l'application."""

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://api.groq.com/openai/v1",
        stt_model: str = "whisper-large-v3-turbo",
        llm_model: str = "openai/gpt-oss-120b",
        reasoning_effort: str = "low",
        timeout: float = 30,
        max_retries: int = 2,
        recorder: CallRecorder | None = None,
    ):
        """Configure le client.

        Args:
            api_key: Clé API Groq.
            base_url: URL de base de l'API.
            stt_model: Modèle de transcription.
            llm_model: Modèle de langage pour l'analyse.
            reasoning_effort: Effort de réflexion des modèles qui raisonnent avant de répondre
                (``low``, ``medium``, ``high``) ; vide pour un modèle qui ne le gère pas.
            timeout: Timeout par tentative, en secondes.
            max_retries: Nombre de nouvelles tentatives.
            recorder: Callback de monitoring des appels.

        Raises:
            ApiError: Si la clé API est absente.
        """
        if not api_key:
            raise ApiError(PROVIDER, "GROQ_API_KEY manquante")
        self.api_key = api_key
        self.reasoning_effort = reasoning_effort
        self.base_url = base_url.rstrip("/")
        self.stt_model = stt_model
        self.llm_model = llm_model
        self.timeout = timeout
        self.max_retries = max_retries
        self.recorder = recorder

    @property
    def _headers(self) -> dict[str, str]:
        """En-têtes d'authentification."""
        return {"Authorization": f"Bearer {self.api_key}"}

    def transcribe(self, audio: bytes, filename: str, language: str = "fr") -> Transcription:
        """Transcrit un fichier audio avec Whisper.

        Args:
            audio: Contenu binaire du fichier audio.
            filename: Nom du fichier (l'extension aide l'API à détecter le format).
            language: Code langue ISO-639-1 attendu (améliore précision et latence).

        Returns:
            La transcription.

        Raises:
            ApiError: En cas d'échec de l'appel ou de transcription vide.
        """
        response = request_with_retry(
            "POST",
            f"{self.base_url}/audio/transcriptions",
            provider=PROVIDER,
            operation="transcription",
            timeout=self.timeout,
            max_retries=self.max_retries,
            recorder=self.recorder,
            headers=self._headers,
            files={"file": (filename, audio)},
            data={
                "model": self.stt_model,
                "language": language,
                "response_format": "verbose_json",
                "temperature": "0",
            },
        )
        payload = response.json()
        text = (payload.get("text") or "").strip()
        if not text:
            raise ApiError(PROVIDER, "transcription vide (audio inaudible ?)")
        return Transcription(text=text, duration=payload.get("duration"), language=language)

    def chat_json(self, system: str, user: str, *, max_tokens: int = 1500) -> dict:
        """Interroge le LLM et impose une réponse JSON.

        Args:
            system: Consigne système.
            user: Message utilisateur.
            max_tokens: Limite de tokens générés, réflexion comprise (maîtrise du coût et de
                la latence, avec une marge pour que le JSON ne soit jamais tronqué).

        Returns:
            L'objet JSON renvoyé par le modèle.

        Raises:
            ApiError: Si l'appel échoue ou si la réponse n'est pas un JSON valide.
        """
        payload = {
            "model": self.llm_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.3,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        if self.reasoning_effort:
            # Sans ce réglage, la réflexion du modèle peut épuiser max_tokens avant le JSON.
            payload["reasoning_effort"] = self.reasoning_effort
        response = request_with_retry(
            "POST",
            f"{self.base_url}/chat/completions",
            provider=PROVIDER,
            operation="analysis",
            timeout=self.timeout,
            max_retries=self.max_retries,
            recorder=self.recorder,
            headers=self._headers,
            json=payload,
        )
        try:
            content = response.json()["choices"][0]["message"]["content"]
            data = json.loads(content)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ApiError(PROVIDER, f"réponse LLM illisible: {exc}") from exc
        if not isinstance(data, dict):
            raise ApiError(PROVIDER, "réponse LLM inattendue (objet JSON attendu)")
        return data
