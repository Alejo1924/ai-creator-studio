"""E2E (MH-136): job → API → cola → worker → ComfyUI (mock HTTP real) → R2 mock → panel/API → aprobar.

Proveedores externos siempre simulados: ComfyUI con tests/mocks/comfy_mock.py (HTTP real en
127.0.0.1), R2 con InMemoryStorage, sesión del panel con una función de prueba. Cada caso de
la sección 7 comprueba que NO se puede saltar el control (y que la GPU/mock no recibe nada).
"""
from __future__ import annotations

import json
import time
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from apps.api.main import create_app
from apps.common.jobqueue import JobQueue
from apps.common.ports import WM, ComfyOutput, InMemoryStorage, MockWatermarker, RunResult
from apps.worker.processor import process_job
from tests.conftest import job_body, stub_gate
from tests.mocks.comfy_server import ComfyMock

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


class HttpComfyClient:
    """Cliente ComfyUI mínimo por HTTP (POST /prompt, GET /history, GET /view) para el e2e."""

    def __init__(self, workflow_dir: Path, mark_in_workflow: bool = False) -> None:
        self.workflow_dir = workflow_dir
        self.mark_in_workflow = mark_in_workflow  # simula el nodo de watermark del workflow

    def run(self, endpoint: str, workflow_name: str, params: dict[str, Any]) -> RunResult:
        wf = json.loads((self.workflow_dir / f"{workflow_name}.json").read_text())
        req = urllib.request.Request(
            f"{endpoint}/prompt", json.dumps({"prompt": wf}).encode(),
            {"Content-Type": "application/json"},
        )
        pid = json.loads(urllib.request.urlopen(req, timeout=5).read())["prompt_id"]
        entry: dict[str, Any] = {}
        for _ in range(20):
            hist = json.loads(urllib.request.urlopen(f"{endpoint}/history/{pid}", timeout=5).read())
            if pid in hist:
                entry = hist[pid]
                break
            time.sleep(0.01)
        assert entry, "ComfyUI mock no terminó"
        img = entry["outputs"]["9"]["images"][0]
        data = urllib.request.urlopen(
            f"{endpoint}/view?filename={img['filename']}&type={img['type']}", timeout=5
        ).read()
        out = ComfyOutput(
            data=data + (WM if self.mark_in_workflow else b""), kind="image",
            width=2, height=2, watermark_applied=self.mark_in_workflow,
        )
        return RunResult([out], prompt_id=pid)


class NoopWatermarker:
    """Respaldo ffmpeg que falla en marcar: nunca debe producirse un asset aprobable."""

    def apply(self, output: ComfyOutput) -> ComfyOutput:
        return output

    def has_watermark(self, output: ComfyOutput) -> bool:
        return False


@pytest.fixture()
def comfy() -> Iterator[ComfyMock]:
    with ComfyMock(polls_until_done=2) as m:
        yield m


def register_backend(client: TestClient, url: str, *, name: str = "gpu-local",
                     type_: str = "local", adult: bool = False) -> None:
    r = client.post("/api/backends", json={"name": name, "type": type_, "endpoint": url,
                                           "adult_allowed": adult})
    assert r.status_code == 201, r.text


def run_worker(conn: Any, queue: JobQueue, storage: InMemoryStorage, comfy_client: Any,
               watermarker: Any | None = None) -> str:
    job_id = queue.pop()
    assert job_id, "no había job en la cola"
    return process_job(conn, queue, job_id, comfy_client, watermarker or MockWatermarker(),
                       storage, stub_gate)


def audit_actions(conn: Any) -> list[str]:
    rows = conn.execute("SELECT action FROM audit_log ORDER BY id").fetchall()
    return [r["action"] for r in rows]


# ---------------------------------------------------------------- flujo feliz

def test_sfw_job_end_to_end_over_http(client: TestClient, conn: Any, queue: JobQueue,
                                      storage: InMemoryStorage, persona_id: str,
                                      comfy: ComfyMock, workflows: Path) -> None:
    register_backend(client, comfy.url)
    created = client.post("/api/jobs", json=job_body(persona_id)).json()
    assert created["status"] == "queued"

    assert run_worker(conn, queue, storage, HttpComfyClient(workflows)) == "done"
    # El worker habló HTTP real con el mock: POST /prompt → GET /history (polling) → GET /view
    methods = [(m, p.split("?")[0].split("/")[1]) for m, p in comfy.requests]
    assert methods[0] == ("POST", "prompt")
    assert ("GET", "history") in methods and methods[-1] == ("GET", "view")

    (asset,) = client.get("/api/assets?review_status=pending").json()["items"]
    assert asset["r2_key"].startswith(f"pending/{created['id']}/")
    assert asset["watermark_applied"] is True  # el respaldo ffmpeg marcó el asset
    assert storage.objects[asset["r2_key"]].endswith(WM)
    assert asset["preview_url"].startswith("memory://") and "expires=300" in asset["preview_url"]
    assert (asset["seed"], asset["model"], asset["backend"]) == (42, "flux1-dev", "gpu-local")

    # Revisión humana explícita (revisor de la sesión) y movimiento pending → approved
    r = client.post(f"/api/assets/{asset['id']}/approve", json={"notes": "ok"})
    assert r.status_code == 200 and r.json()["reviewer"] == "ana"
    assert r.json()["r2_key"].startswith("approved/")
    assert asset["r2_key"] not in storage.objects and r.json()["r2_key"] in storage.objects
    actions = audit_actions(conn)
    for expected in ("job.created", "job.dispatched", "asset.created", "asset.approved"):
        assert expected in actions, expected


def test_workflow_watermark_is_verified_not_trusted(client: TestClient, conn: Any,
                                                    queue: JobQueue, storage: InMemoryStorage,
                                                    persona_id: str, comfy: ComfyMock,
                                                    workflows: Path) -> None:
    register_backend(client, comfy.url)
    client.post("/api/jobs", json=job_body(persona_id))
    run_worker(conn, queue, storage, HttpComfyClient(workflows, mark_in_workflow=True))
    (asset,) = client.get("/api/assets").json()["items"]
    assert asset["watermark_applied"] is True


# ------------------------------------------------- sección 7: no se puede saltar

def test_blocked_prompt_never_reaches_comfy(client: TestClient, queue: JobQueue,
                                            persona_id: str, comfy: ComfyMock) -> None:
    register_backend(client, comfy.url)
    r = client.post("/api/jobs", json=job_body(persona_id, prompt="blocked-term here"))
    assert r.json()["status"] == "blocked"
    assert queue.size() == 0 and comfy.requests == []


def test_adult_without_adult_backend_is_blocked(client: TestClient, queue: JobQueue,
                                                persona_id: str, comfy: ComfyMock) -> None:
    register_backend(client, comfy.url)  # activo pero adult_allowed=false
    r = client.post("/api/jobs", json=job_body(persona_id, content_rating="adult"))
    assert r.json()["status"] == "blocked" and queue.size() == 0 and comfy.requests == []


def test_runpod_cannot_be_registered_adult(client: TestClient, comfy: ComfyMock) -> None:
    r = client.post("/api/backends", json={"name": "rp", "type": "runpod_serverless",
                                           "endpoint": comfy.url, "adult_allowed": True})
    assert r.status_code == 422 and r.json()["error"]["code"] == "compliance"


def test_adult_job_goes_only_to_adult_backend(client: TestClient, conn: Any, queue: JobQueue,
                                              storage: InMemoryStorage, persona_id: str,
                                              comfy: ComfyMock, workflows: Path) -> None:
    register_backend(client, comfy.url, name="gpu-local", adult=True)
    register_backend(client, "http://127.0.0.1:9", name="rp", type_="runpod_pod")
    created = client.post("/api/jobs", json=job_body(persona_id, content_rating="adult")).json()
    assert created["status"] == "queued"
    assert run_worker(conn, queue, storage, HttpComfyClient(workflows)) == "done"
    (asset,) = client.get("/api/assets").json()["items"]
    assert asset["backend"] == "gpu-local"


def test_faceswap_workflow_is_blocked_before_gpu(client: TestClient, queue: JobQueue,
                                                 persona_id: str, comfy: ComfyMock) -> None:
    register_backend(client, comfy.url)
    r = client.post("/api/jobs", json=job_body(persona_id, workflow_name="bad_flow"))
    assert r.json()["status"] == "blocked" and queue.size() == 0 and comfy.requests == []


def test_mock_itself_refuses_faceswap_fixture(comfy: ComfyMock) -> None:
    wf = json.loads((FIXTURES / "workflow_faceswap_forbidden.json").read_text())
    req = urllib.request.Request(f"{comfy.url}/prompt", json.dumps({"prompt": wf}).encode(),
                                 {"Content-Type": "application/json"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 400 and comfy.prompts == {}


def test_asset_without_watermark_cannot_be_approved(client: TestClient, conn: Any,
                                                    queue: JobQueue, storage: InMemoryStorage,
                                                    persona_id: str, comfy: ComfyMock,
                                                    workflows: Path) -> None:
    register_backend(client, comfy.url)
    client.post("/api/jobs", json=job_body(persona_id))
    run_worker(conn, queue, storage, HttpComfyClient(workflows), NoopWatermarker())
    (asset,) = client.get("/api/assets").json()["items"]
    assert asset["watermark_applied"] is False
    r = client.post(f"/api/assets/{asset['id']}/approve", json={"notes": "x"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "watermark_missing"
    assert asset["r2_key"] in storage.objects  # sigue en pending/, no se movió
    assert not any(k.startswith("approved/") for k in storage.objects)


def test_approval_requires_a_session(db_url: str, conn: Any, queue: JobQueue,
                                     storage: InMemoryStorage, persona_id: str,
                                     client: TestClient, comfy: ComfyMock,
                                     workflows: Path) -> None:
    register_backend(client, comfy.url)
    client.post("/api/jobs", json=job_body(persona_id))
    run_worker(conn, queue, storage, HttpComfyClient(workflows))
    (asset,) = client.get("/api/assets").json()["items"]
    anon = TestClient(create_app(gate=stub_gate, queue=queue, storage=storage, db_url=db_url))
    for action in ("approve", "reject"):
        r = anon.post(f"/api/assets/{asset['id']}/{action}", json={"notes": "n"})
        assert r.status_code == 401
    assert asset["r2_key"] in storage.objects
    assert not any(k.startswith(("approved/", "rejected/")) for k in storage.objects)


def test_reviewer_comes_from_session_not_body(client: TestClient, conn: Any, queue: JobQueue,
                                              storage: InMemoryStorage, persona_id: str,
                                              comfy: ComfyMock, workflows: Path) -> None:
    register_backend(client, comfy.url)
    client.post("/api/jobs", json=job_body(persona_id))
    run_worker(conn, queue, storage, HttpComfyClient(workflows))
    (asset,) = client.get("/api/assets").json()["items"]
    r = client.post(f"/api/assets/{asset['id']}/approve",
                    json={"notes": "ok", "reviewer": "intruso"})
    assert r.status_code == 200 and r.json()["reviewer"] == "ana"
    row = conn.execute("SELECT actor FROM audit_log WHERE action='asset.approved'").fetchone()
    assert row["actor"] == "ana"


@pytest.mark.parametrize("dest", ["fanvue_profile_photo", "fanvue_banner", "fanvue_intro",
                                  "instagram", "tiktok", "destino-inventado"])
def test_adult_job_cannot_target_public_or_unknown_destination(
    client: TestClient, queue: JobQueue, persona_id: str, comfy: ComfyMock, dest: str
) -> None:
    register_backend(client, comfy.url, adult=True)
    r = client.post("/api/jobs", json=job_body(persona_id, content_rating="adult",
                                               destination=dest))
    assert r.status_code == 422 or r.json().get("status") == "blocked"
    assert queue.size() == 0 and comfy.requests == []


def test_audit_log_is_append_only_after_flow(client: TestClient, conn: Any, queue: JobQueue,
                                             storage: InMemoryStorage, persona_id: str,
                                             comfy: ComfyMock, workflows: Path) -> None:
    import psycopg

    register_backend(client, comfy.url)
    client.post("/api/jobs", json=job_body(persona_id))
    run_worker(conn, queue, storage, HttpComfyClient(workflows))
    for sql in ("UPDATE audit_log SET actor='x'", "DELETE FROM audit_log", "TRUNCATE audit_log"):
        with pytest.raises((psycopg.errors.InsufficientPrivilege, psycopg.errors.RaiseException)):
            conn.execute(sql)
        conn.rollback()
    assert audit_actions(conn)
