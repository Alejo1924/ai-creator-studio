"""Notifier de Telegram: avisa que hay assets pending de revisión (hito 8).

Reglas:
- Solo avisa; nunca aprueba ni publica nada (sec. 7.4).
- El mensaje NO incluye prompts, vistas previas ni URLs prefirmadas ni contenido
  del asset (sec. 7.8): solo conteos, ids y clasificación.
- Un fallo de Telegram nunca rompe el procesamiento del job.
- El token solo se lee del entorno (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID) y nunca
  se escribe en logs; sin ellos se usa el mock.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

import httpx

log = logging.getLogger("notifier")

MAX_LISTED = 5


@dataclass(frozen=True)
class PendingAsset:
    id: str
    kind: str
    content_rating: str


class Notifier(Protocol):
    def notify_pending(self, new_assets: Sequence[PendingAsset], pending_total: int) -> bool:
        """Avisa de assets nuevos pendientes. True si el aviso salió; nunca lanza."""


def build_message(new_assets: Sequence[PendingAsset], pending_total: int) -> str:
    lines = [f"Nuevos assets pendientes de revisión: {len(new_assets)} (total pendientes: {pending_total})"]
    for a in list(new_assets)[:MAX_LISTED]:
        lines.append(f"- {a.kind} {a.content_rating} {a.id}")
    if len(new_assets) > MAX_LISTED:
        lines.append(f"... y {len(new_assets) - MAX_LISTED} más")
    lines.append("Revisa y decide en el panel; nada se publica sin tu acción.")
    return "\n".join(lines)


class MockNotifier:
    def __init__(self) -> None:
        self.messages: list[str] = []

    def notify_pending(self, new_assets: Sequence[PendingAsset], pending_total: int) -> bool:
        self.messages.append(build_message(new_assets, pending_total))
        return True


class TelegramNotifier:
    def __init__(
        self, token: str, chat_id: str, client: httpx.Client | None = None, timeout_s: float = 10.0
    ):
        self._url = f"https://api.telegram.org/bot{token}/sendMessage"
        self._chat_id = chat_id
        self._client = client or httpx.Client(timeout=timeout_s)

    def notify_pending(self, new_assets: Sequence[PendingAsset], pending_total: int) -> bool:
        if not new_assets:
            return False
        try:
            r = self._client.post(
                self._url,
                json={"chat_id": self._chat_id, "text": build_message(new_assets, pending_total),
                      "disable_web_page_preview": True},
            )
            r.raise_for_status()
            return True
        except Exception as exc:  # noqa: BLE001
            # Solo el tipo: el mensaje de httpx puede incluir la URL con el token.
            log.warning("no se pudo avisar por Telegram (%s)", type(exc).__name__)
            return False


def load_notifier() -> Notifier:
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if token and chat:
        return TelegramNotifier(token, chat)
    log.warning("Telegram sin configurar: se usa el notifier mock")
    return MockNotifier()
