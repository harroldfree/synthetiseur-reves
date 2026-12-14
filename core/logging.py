"""Formatage JSON des logs et identifiant de requête partagé."""

import json
import logging
from contextvars import ContextVar
from datetime import UTC, datetime

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")

_RESERVED = set(vars(logging.makeLogRecord({})).keys()) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    """Formate chaque enregistrement de log en une ligne JSON.

    Les champs passés via ``extra=`` sont ajoutés tels quels, ce qui permet
    de filtrer facilement les logs dans Render (ex. ``"event": "api_call"``).
    """

    def format(self, record: logging.LogRecord) -> str:
        """Sérialise l'enregistrement.

        Args:
            record: Enregistrement de log.

        Returns:
            Une ligne JSON.
        """
        payload = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": getattr(record, "request_id", None) or request_id_var.get(),
        }
        for key, value in vars(record).items():
            if key not in _RESERVED and key not in payload:
                payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)
