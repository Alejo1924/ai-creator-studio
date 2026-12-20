from __future__ import annotations

import time

import psycopg
import pytest
from fastapi.testclient import TestClient

from apps.api.main import create_app
from apps.common.gate import _fail_closed
from apps.common.jobqueue import JobQueue
from apps.common.ports import InMemoryStorage, MockComfyClient, MockWatermarker
from apps.worker.processor import process_job
from tests.conftest import add_backend, job_body, stub_gate


def run_one(conn, queue, comfy=None, wm=None, storage=None):  # type: ignore[no-untyped-def]
    job_id = queue.pop()
    assert job_id
    return job_id, process_job(conn, queue, job_id, comfy or MockComfyClient(),
                               wm or MockWatermarker(), storage or InMemoryStorage(), stub_gate)


# --- Compliance / enrutamiento -------------------------------------------------

def test_blocked_prompt_is_blocked_and_not_enqueued(client: TestClient, queue: JobQueue, persona_id: str):
    add_backend(client)
    r = client.post("/api/jobs", json=job_body(persona_id, prompt="blocked-term here"))
    assert r.json()["status"] == "blocked"
    assert queue.size() == 0


def test_faceswap_workflow_blocked_before_gpu(client: TestClient, queue: JobQueue, persona_id: str):
    add_backend(client)
    r = client.post("/api/jobs", json=job_body(persona_id, workflow_name="bad_flow"))
    assert r.json()["status"] == "blocked" and queue.size() == 0


def test_missing_workflow_blocks(client: TestClient, queue: JobQueue, persona_id: str):
    add_backend(client)
    r = client.post("/api/jobs", json=job_body(persona_id, workflow_name="../etc/passwd"))
    assert r.json()["status"] == "blocked" and queue.size() == 0


def test_worker_reevaluates_gate_and_never_calls_comfy(client, conn, queue, persona_id):  # type: ignore[no-untyped-def]
    add_backend(client)
    jid = client.post("/api/jobs", json=job_body(persona_id)).json()["id"]
    # El workflow se contamina después de encolar: el worker debe re-evaluar y bloquear.
    from apps.common import service
    (service.WORKFLOWS_DIR / "txt2img_flux.json").write_text('{"1": {"class_type": "ReActorFaceSwap"}}')
    comfy = MockComfyClient()
    _, out = run_one(conn, queue, comfy)
    assert out == "blocked" and comfy.calls == []
    assert client.get(f"/api/jobs/{jid}").json()["status"] == "blocked"


@pytest.mark.parametrize("dest", ["fanvue_profile", "fanvue_banner", "fanvue_intro", "instagram", "tiktok"])
def test_public_destinations_reject_adult(client: TestClient, dest: str, persona_id: str):
    r = client.post("/api/jobs", json=job_body(persona_id, content_rating="adult", destination=dest))
    assert r.status_code == 422


def test_unknown_destination_rejected(client: TestClient, persona_id: str):
    r = client.post("/api/jobs", json=job_body(persona_id, destination="fanvue_profile_x"))
    assert r.status_code == 422


def test_adapter_maps_every_public_destination_and_blocks_unknown(monkeypatch):  # type: ignore[no-untyped-def]
    import sys
    import types
    from dataclasses import dataclass

    from apps.common.gate import _TARGETS, load_gate

    seen: list[tuple[str, ...]] = []

    @dataclass
    class JobRequest:
        content_rating: str
        prompt: str
        apparent_age_min: int
        negative_prompt: str = ""
        targets: tuple[str, ...] = ()
        workflow: object = None

    @dataclass
    class Decision:
        status: str = "blocked"
        backend_id: str | None = None
        reasons: tuple[str, ...] = ()

    def evaluate_job(job, backends):  # type: ignore[no-untyped-def]
        seen.append(job.targets)
        return Decision()

    gate_mod = types.ModuleType("core.compliance.gate")
    gate_mod.JobRequest, gate_mod.evaluate_job = JobRequest, evaluate_job  # type: ignore[attr-defined]
    routing = types.ModuleType("core.compliance.routing")
    routing.Backend = object  # type: ignore[attr-defined]
    for name, mod in (("core", types.ModuleType("core")), ("core.compliance", types.ModuleType("core.compliance")),
                      ("core.compliance.gate", gate_mod), ("core.compliance.routing", routing)):
        monkeypatch.setitem(sys.modules, name, mod)
    gate = load_gate()
    base = {"prompt": "p", "negative_prompt": "", "content_rating": "adult",
            "apparent_age_min": 25, "backends": []}
    for use in _TARGETS:
        gate(intended_use=use, **base)
    assert [t[0] for t in seen] == list(_TARGETS.values())  # nunca targets vacíos
    seen.clear()
    assert gate(intended_use="algo_raro", **base).allowed is False
    assert seen == []  # ni siquiera llega al Gate: bloqueado por destino desconocido


def test_spoofed_watermark_flag_is_verified(client: TestClient, conn, queue: JobQueue, persona_id: str):  # type: ignore[no-untyped-def]
    add_backend(client)
    client.post("/api/jobs", json=job_body(persona_id))
    # ComfyUI dice watermark_applied=True sin marca real: el worker la verifica y la aplica.
    run_one(conn, queue, MockComfyClient(workflow_watermarks=False, spoof_flag=True))
    (asset,) = client.get("/api/assets").json()["items"]
    assert asset["watermark_applied"] is True


def test_gate_unavailable_fails_closed():
    out = _fail_closed(prompt="x")
    assert out.allowed is False and out.backend_id is None


def test_adult_without_authorized_backend_is_blocked(client: TestClient, queue: JobQueue, persona_id: str):
    add_backend(client)  # RunPod, adult_allowed=false
    r = client.post("/api/jobs", json=job_body(persona_id, content_rating="adult"))
    assert r.json()["status"] == "blocked"
    assert queue.size() == 0


def test_adult_routes_only_to_adult_backend(client: TestClient, queue: JobQueue, persona_id: str):
    add_backend(client)
    local = add_backend(client, "gpu-local", "local", adult=True)
    r = client.post("/api/jobs", json=job_body(persona_id, content_rating="adult"))
    assert r.json()["status"] == "queued"
    assert r.json()["backend_id"] == local["id"]


def test_runpod_adult_rejected_by_api_and_db(client: TestClient, db_url: str):
    r = client.post("/api/backends", json={"name": "r", "type": "runpod_serverless", "endpoint": "e",
                                       "adult_allowed": True})
    assert r.status_code == 422 and r.json()["error"]["code"] == "compliance"
    with psycopg.connect(db_url) as c, pytest.raises(psycopg.errors.CheckViolation):
        c.execute("INSERT INTO backends (name,type,endpoint,adult_allowed)"
                  " VALUES ('r2','runpod_pod','e',true)")


def test_persona_age_below_25_rejected(client: TestClient, db_url: str):
    r = client.post("/api/personas", json={"name": "x", "lora_trigger": "t", "apparent_age_min": 24})
    assert r.status_code == 422
    with psycopg.connect(db_url) as c, pytest.raises(psycopg.errors.CheckViolation):
        c.execute("INSERT INTO personas (name,lora_trigger,apparent_age_min) VALUES ('x','t',24)")


def test_public_use_requires_sfw(client: TestClient, db_url: str, persona_id: str):
    r = client.post("/api/jobs", json=job_body(persona_id, content_rating="adult", intended_use="instagram"))
    assert r.status_code == 422
    with psycopg.connect(db_url) as c, pytest.raises(psycopg.errors.CheckViolation):
        c.execute("INSERT INTO jobs (persona_id,type,content_rating,intended_use,prompt,seed,"
                  "workflow_name,status) VALUES (%s,'image','adult','tiktok','p',1,'w','blocked')",
                  (persona_id,))


def test_db_rejects_adult_job_on_non_adult_backend(client: TestClient, db_url: str, persona_id: str):
    b = add_backend(client)
    with psycopg.connect(db_url) as c, pytest.raises(psycopg.errors.RaiseException):
        c.execute("INSERT INTO jobs (persona_id,type,content_rating,prompt,seed,workflow_name,"
                  "backend_id,status) VALUES (%s,'image','adult','p',1,'w',%s,'queued')",
                  (persona_id, b["id"]))


# --- Audit log -----------------------------------------------------------------

def test_audit_log_is_append_only(client: TestClient, conn, persona_id: str):  # type: ignore[no-untyped-def]
    add_backend(client)
    client.post("/api/jobs", json=job_body(persona_id))
    for sql in ("UPDATE audit_log SET actor='x'", "DELETE FROM audit_log", "TRUNCATE audit_log"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(sql)  # type: ignore[arg-type]
        conn.rollback()


# --- Cola ------------------------------------------------------------------------

def test_priority_then_fifo(queue: JobQueue):
    queue.enqueue("low", 9)
    queue.enqueue("a", 1)
    time.sleep(0.01)
    queue.enqueue("b", 1)
    assert [queue.pop(), queue.pop(), queue.pop()] == ["a", "b", "low"]


def test_retry_then_success(client: TestClient, conn, queue: JobQueue, persona_id: str):  # type: ignore[no-untyped-def]
    add_backend(client)
    client.post("/api/jobs", json=job_body(persona_id))
    comfy = MockComfyClient(fail_times=1)
    _, out = run_one(conn, queue, comfy)
    assert out == "retry"
    _, out = run_one(conn, queue, comfy)
    assert out == "done"


def test_retries_exhausted_marks_failed(client: TestClient, conn, queue: JobQueue, persona_id: str):  # type: ignore[no-untyped-def]
    add_backend(client)
    jid = client.post("/api/jobs", json=job_body(persona_id)).json()["id"]
    comfy = MockComfyClient(fail_times=99)
    outs = [run_one(conn, queue, comfy)[1] for _ in range(3)]
    assert outs == ["retry", "retry", "failed"]
    assert client.get(f"/api/jobs/{jid}").json()["status"] == "failed"


# --- Flujo completo y revisión humana --------------------------------------------

def test_end_to_end_approve_moves_prefix_and_audits(
    client: TestClient, conn, queue: JobQueue, storage: InMemoryStorage, persona_id: str  # type: ignore[no-untyped-def]
):
    add_backend(client)
    client.post("/api/jobs", json=job_body(persona_id))
    jid, out = run_one(conn, queue, storage=storage)
    assert out == "done"
    (asset,) = client.get("/api/assets").json()["items"]
    assert asset["r2_key"].startswith(f"pending/{jid}/") and asset["review_status"] == "pending"
    assert client.get(f"/api/jobs/{jid}").json()["assets"][0]["id"] == asset["id"]

    assert asset["preview_url"] and asset["backend"] == "pod" and asset["seed"] == 42
    r = client.post(f"/api/assets/{asset['id']}/approve", json={"notes": "ok"})
    assert r.status_code == 200 and r.json()["r2_key"].startswith("approved/")
    assert r.json()["reviewer"] == "ana"  # sale de la sesión
    assert client.post(f"/api/assets/{asset['id']}/approve", json={}).json()["error"]["code"] == "already_reviewed"
    assert r.json()["r2_key"] in storage.objects and asset["r2_key"] not in storage.objects

    rows = conn.execute("SELECT * FROM audit_log WHERE action='asset.approved'").fetchall()
    p = rows[0]["payload_json"]
    assert rows[0]["actor"] == "ana"
    assert (p["prompt"], p["seed"], p["model"], p["lora"], p["reviewer"]) == (
        "a woman drinking coffee at a cafe", 42, "flux1-dev", "l.safetensors", "ana")
    assert p["backend"] == "pod" and p["job_id"] == jid


def test_asset_without_watermark_cannot_be_approved(
    client: TestClient, conn, queue: JobQueue, persona_id: str  # type: ignore[no-untyped-def]
):
    add_backend(client)
    client.post("/api/jobs", json=job_body(persona_id))
    # Workflow sin marca y respaldo ffmpeg que "no marca": el job falla, no se crea asset aprobable.
    class NoOpWM:
        def apply(self, output):  # type: ignore[no-untyped-def]
            return output  # no aplica marca

        def has_watermark(self, output):  # type: ignore[no-untyped-def]
            return False
    run_one(conn, queue, MockComfyClient(workflow_watermarks=False), NoOpWM())  # type: ignore[arg-type]
    (asset,) = client.get("/api/assets").json()["items"]
    assert asset["watermark_applied"] is False
    r = client.post(f"/api/assets/{asset['id']}/approve", json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "watermark_missing"
    with pytest.raises(psycopg.errors.RaiseException):
        conn.execute("UPDATE assets SET review_status='approved', reviewer='ana' WHERE id=%s",
                     (asset["id"],))
    conn.rollback()


def test_ffmpeg_fallback_sets_watermark(client: TestClient, conn, queue: JobQueue, persona_id: str):  # type: ignore[no-untyped-def]
    add_backend(client)
    client.post("/api/jobs", json=job_body(persona_id))
    run_one(conn, queue, MockComfyClient(workflow_watermarks=False))
    (asset,) = client.get("/api/assets").json()["items"]
    assert asset["watermark_applied"] is True


def test_reviewed_asset_is_final(client: TestClient, conn, queue: JobQueue, storage: InMemoryStorage, persona_id: str):  # type: ignore[no-untyped-def]
    add_backend(client)
    client.post("/api/jobs", json=job_body(persona_id))
    run_one(conn, queue, storage=storage)
    (asset,) = client.get("/api/assets").json()["items"]
    r = client.post(f"/api/assets/{asset['id']}/reject", json={})
    assert r.status_code == 422 and r.json()["error"]["code"] == "notes_required"
    assert client.post(f"/api/assets/{asset['id']}/reject", json={"notes": "parece menor"}).status_code == 200
    assert client.post(f"/api/assets/{asset['id']}/approve", json={}).status_code == 409


def test_unauthenticated_cannot_review(db_url: str, queue: JobQueue, storage: InMemoryStorage):
    app = TestClient(create_app(gate=stub_gate, queue=queue, storage=storage, db_url=db_url))
    assert app.get("/api/health").status_code == 200
    r = app.post("/api/assets/00000000-0000-0000-0000-000000000000/approve", json={})
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthenticated"
