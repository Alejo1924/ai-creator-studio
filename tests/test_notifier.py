from __future__ import annotations

import json
from collections.abc import Sequence

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.common.jobqueue import JobQueue
from apps.common.notifier import (
    MockNotifier,
    PendingAsset,
    TelegramNotifier,
    build_message,
    load_notifier,
)
from apps.common.ports import InMemoryStorage, MockComfyClient, MockWatermarker
from apps.worker.processor import process_job
from tests.conftest import add_backend, job_body, stub_gate

FAKE = "fake-value-abc"  # valor falso de prueba, no es una credencial real
ASSETS = [PendingAsset("a1", "image", "sfw")]


def _run(conn, queue, notifier):  # type: ignore[no-untyped-def]
    jid = queue.pop()
    return process_job(conn, queue, jid, MockComfyClient(), MockWatermarker(),
                       InMemoryStorage(), stub_gate, notifier)


def test_message_has_no_prompt_or_urls():
    msg = build_message(ASSETS * 8, 8)
    assert "a1" in msg and "http" not in msg and "prompt" not in msg.lower()
    assert "... y 3 más" in msg and "total pendientes: 8" in msg


def test_telegram_posts_to_api_and_returns_true():
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={"ok": True})

    n = TelegramNotifier(FAKE, "42", httpx.Client(transport=httpx.MockTransport(handler)))
    assert n.notify_pending(ASSETS, 1) is True
    assert seen[0].url.path == f"/bot{FAKE}/sendMessage"
    body = json.loads(seen[0].content)
    assert body["chat_id"] == "42" and "pendientes" in body["text"]


def test_telegram_failure_never_raises_nor_leaks_value(caplog: pytest.LogCaptureFixture):
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom " + str(req.url))

    n = TelegramNotifier(FAKE, "42", httpx.Client(transport=httpx.MockTransport(handler)))
    assert n.notify_pending(ASSETS, 1) is False
    assert FAKE not in caplog.text


def test_telegram_http_error_returns_false():
    n = TelegramNotifier(FAKE, "42", httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(401))))
    assert n.notify_pending(ASSETS, 1) is False


def test_load_notifier_mock_when_unconfigured(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    assert isinstance(load_notifier(), MockNotifier)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", FAKE)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    assert isinstance(load_notifier(), TelegramNotifier)


def test_worker_notifies_when_asset_pending(client: TestClient, conn, queue: JobQueue, persona_id: str):  # type: ignore[no-untyped-def]
    add_backend(client)
    client.post("/api/jobs", json=job_body(persona_id))
    mock = MockNotifier()
    assert _run(conn, queue, mock) == "done"
    assert len(mock.messages) == 1 and "total pendientes: 1" in mock.messages[0]


def test_notifier_failure_does_not_break_job(client: TestClient, conn, queue: JobQueue, persona_id: str):  # type: ignore[no-untyped-def]
    class Boom:
        def notify_pending(self, new_assets: Sequence[PendingAsset], pending_total: int) -> bool:
            raise RuntimeError("telegram caído")

    add_backend(client)
    jid = client.post("/api/jobs", json=job_body(persona_id)).json()["id"]
    assert _run(conn, queue, Boom()) == "done"
    assert client.get(f"/api/jobs/{jid}").json()["status"] == "done"


def test_blocked_job_sends_no_notification(client: TestClient, conn, queue: JobQueue, persona_id: str):  # type: ignore[no-untyped-def]
    from apps.common import service

    add_backend(client)
    client.post("/api/jobs", json=job_body(persona_id))
    mock = MockNotifier()
    (service.WORKFLOWS_DIR / "txt2img_flux.json").write_text('{"1": {"class_type": "ReActorFaceSwap"}}')
    assert _run(conn, queue, mock) == "blocked"
    assert mock.messages == []
