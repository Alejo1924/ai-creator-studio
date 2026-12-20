from __future__ import annotations

from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from apps.common.jobqueue import JobQueue
from apps.common.media_watermark import CoreMediaWatermarker
from apps.common.ports import (
    ComfyOutput,
    InMemoryStorage,
    MockComfyClient,
    MockWatermarker,
    RunResult,
)
from apps.worker.processor import process_job
from core.comfy.motion import build_i2v_workflow
from core.comfy.workflows import WorkflowError, validate_workflow
from tests.conftest import add_backend, job_body, stub_gate


def _asset(conn: psycopg.Connection[dict[str, Any]], persona_id: str, status: str = "approved",
           rating: str = "sfw", kind: str = "image") -> str:
    """Asset origen sintético leído de la BD (job de origen + asset)."""
    j = conn.execute(
        "INSERT INTO jobs (persona_id,type,content_rating,prompt,seed,workflow_name,status)"
        " VALUES (%s,'image',%s,'p',1,'txt2img_flux','blocked') RETURNING id", (persona_id, rating)
    ).fetchone()
    assert j is not None
    a = conn.execute(
        "INSERT INTO assets (job_id,r2_key,kind,watermark_applied)"
        " VALUES (%s, 'pending/' || %s || '/a.png', %s, true) RETURNING id",
        (j["id"], j["id"], kind),
    ).fetchone()
    assert a is not None
    if status != "pending":  # la revisión humana la hace un revisor; aquí se simula en la BD
        conn.execute(
            "UPDATE assets SET review_status=%s, r2_key=%s || '/' || job_id || '/a.png',"
            " reviewer='ana' WHERE id=%s", (status, status, a["id"]),
        )
    conn.commit()
    return str(a["id"])


def _post_i2v(client: TestClient, persona_id: str, src: str, **over: object) -> dict[str, Any]:
    r = client.post("/api/jobs", json=job_body(persona_id, type="video", source_asset_id=src,
                                                **over))
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


def _run(conn, queue, comfy):  # type: ignore[no-untyped-def]
    jid = queue.pop()
    return process_job(conn, queue, jid, comfy, MockWatermarker(), InMemoryStorage(), stub_gate)


class SpyComfy(MockComfyClient):
    """Valida el workflow I2V real dentro de run(): solo pasa con approved_inputs vigente."""

    def run(self, endpoint: str, workflow_name: str, params: dict[str, Any]) -> RunResult:
        wf = build_i2v_workflow("gentle_breeze", params["input_image"], 1)
        validate_workflow(wf)  # lanza WorkflowError si el worker no declaró el asset
        return super().run(endpoint, workflow_name, params)


def test_approved_asset_runs_with_declared_input(client: TestClient, conn, queue: JobQueue, persona_id: str) -> None:  # type: ignore[no-untyped-def]
    add_backend(client)
    src = _asset(conn, persona_id)
    _post_i2v(client, persona_id, src)
    comfy = SpyComfy()
    assert _run(conn, queue, comfy) == "done"
    assert comfy.calls[0][2]["input_image"] == f"{src}.png"
    # fuera del worker, el mismo nombre NO está declarado: el contexto no se filtra
    with pytest.raises(WorkflowError):
        validate_workflow(build_i2v_workflow("gentle_breeze", f"{src}.png", 1))


@pytest.mark.parametrize("status", ["pending", "rejected"])
def test_non_approved_asset_blocked_zero_posts(client: TestClient, conn, queue: JobQueue, persona_id: str, status: str) -> None:  # type: ignore[no-untyped-def]
    add_backend(client)
    src = _asset(conn, persona_id, status=status)
    out = _post_i2v(client, persona_id, src)
    assert out["status"] == "blocked" and queue.size() == 0
    # Defensa del worker: aunque el job llegara a la cola, no hay POST.
    jid = conn.execute(
        "INSERT INTO jobs (persona_id,type,prompt,seed,workflow_name,status,backend_id,source_asset_id)"
        " VALUES (%s,'video','p',1,'txt2img_flux','queued',(SELECT id FROM backends LIMIT 1),%s)"
        " RETURNING id", (persona_id, src)).fetchone()["id"]
    conn.commit()
    queue.enqueue(str(jid), 5)
    comfy = MockComfyClient()
    assert _run(conn, queue, comfy) == "blocked" and comfy.calls == []


def test_sfw_job_with_adult_asset_blocked(client: TestClient, conn, queue: JobQueue, persona_id: str) -> None:  # type: ignore[no-untyped-def]
    add_backend(client, "local", "local", adult=True)
    src = _asset(conn, persona_id, rating="adult")
    out = _post_i2v(client, persona_id, src, content_rating="sfw")
    assert out["status"] == "blocked" and "rating" in (out["error"] or "") and queue.size() == 0
    jid = conn.execute(
        "INSERT INTO jobs (persona_id,type,content_rating,prompt,seed,workflow_name,status,"
        "backend_id,source_asset_id) VALUES (%s,'video','sfw','p',1,'txt2img_flux','queued',"
        "(SELECT id FROM backends LIMIT 1),%s) RETURNING id", (persona_id, src)).fetchone()["id"]
    conn.commit()
    queue.enqueue(str(jid), 5)
    comfy = MockComfyClient()
    assert _run(conn, queue, comfy) == "blocked" and comfy.calls == []


def test_adult_job_with_sfw_asset_allowed_rating_not_lower(client: TestClient, conn, queue: JobQueue, persona_id: str) -> None:  # type: ignore[no-untyped-def]
    add_backend(client, "local", "local", adult=True)
    src = _asset(conn, persona_id, rating="sfw")
    assert _post_i2v(client, persona_id, src, content_rating="adult")["status"] == "queued"


@pytest.mark.parametrize("src", ["no-es-uuid", "00000000-0000-0000-0000-000000000000"])
def test_unknown_or_malformed_source_rejected(client: TestClient, conn, persona_id: str, src: str) -> None:  # type: ignore[no-untyped-def]
    add_backend(client)
    r = client.post("/api/jobs", json=job_body(persona_id, type="video", source_asset_id=src))
    assert r.status_code == 422 or r.json()["status"] == "blocked"


def test_non_image_asset_blocked(client: TestClient, conn, persona_id: str) -> None:  # type: ignore[no-untyped-def]
    add_backend(client)
    src = _asset(conn, persona_id, kind="video")
    assert _post_i2v(client, persona_id, src)["status"] == "blocked"


def test_core_media_watermarker_flag_comes_from_finalize_video(monkeypatch: pytest.MonkeyPatch) -> None:
    from apps.common import media_watermark as mw

    class R:
        def __init__(self, path: Path, ok: bool) -> None:
            self.path, self.watermark_applied = path, ok

    def fake(ok: bool):  # type: ignore[no-untyped-def]
        def f(raw: Path, out: Path) -> R:
            Path(out).write_bytes(b"marked")
            return R(Path(out), ok)
        return f

    wm = CoreMediaWatermarker()
    o = ComfyOutput(data=b"raw", kind="video", width=1, height=1, watermark_applied=True)
    assert wm.has_watermark(o) is False  # el flag del workflow no se cree
    monkeypatch.setattr(mw, "finalize_video", fake(False))
    o = wm.apply(o)
    assert o.watermark_applied is False and wm.has_watermark(o) is False and o.data == b"raw"
    monkeypatch.setattr(mw, "finalize_video", fake(True))
    o = wm.apply(o)
    assert o.watermark_applied is True and wm.has_watermark(o) and o.data == b"marked"
