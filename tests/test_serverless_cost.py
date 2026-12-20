from __future__ import annotations

import psycopg
import pytest
from fastapi.testclient import TestClient

from apps.common.jobqueue import JobQueue
from apps.common.ports import InMemoryStorage, MockComfyClient, MockWatermarker
from apps.worker.processor import process_job
from tests.conftest import add_backend, job_body, stub_gate


def _run(conn, queue, comfy):  # type: ignore[no-untyped-def]
    jid = queue.pop()
    return jid, process_job(conn, queue, jid, comfy, MockWatermarker(), InMemoryStorage(),
                            stub_gate)


def _audit_done(conn, jid):  # type: ignore[no-untyped-def]
    return conn.execute(
        "SELECT payload_json FROM audit_log WHERE entity_id=%s AND action='job.done'", (jid,)
    ).fetchone()["payload_json"]


def test_serverless_job_records_cost_in_job_and_audit(client: TestClient, conn, queue: JobQueue, persona_id: str):  # type: ignore[no-untyped-def]
    add_backend(client, "rp-serverless", "runpod_serverless")
    client.post("/api/jobs", json=job_body(persona_id))
    jid, out = _run(conn, queue, MockComfyClient(cost_usd=0.0123456789))
    assert out == "done"
    job = client.get(f"/api/jobs/{jid}").json()
    assert float(job["cost_usd"]) == pytest.approx(0.012346)
    p = _audit_done(conn, jid)
    assert p["cost_usd"] == pytest.approx(0.012346) and p["backend_type"] == "runpod_serverless"


@pytest.mark.parametrize("bad", [None, -1.0, float("nan"), float("inf")])
def test_missing_or_invalid_cost_is_null(client: TestClient, conn, queue: JobQueue, persona_id: str, bad):  # type: ignore[no-untyped-def]
    add_backend(client, "rp-serverless", "runpod_serverless")
    client.post("/api/jobs", json=job_body(persona_id))
    jid, out = _run(conn, queue, MockComfyClient(cost_usd=bad))
    assert out == "done"
    assert client.get(f"/api/jobs/{jid}").json()["cost_usd"] is None


def test_worker_picks_adapter_by_backend_type(client: TestClient, conn, queue: JobQueue, persona_id: str):  # type: ignore[no-untyped-def]
    add_backend(client, "rp-serverless", "runpod_serverless")
    client.post("/api/jobs", json=job_body(persona_id))
    seen: list[str] = []

    def factory(backend):  # type: ignore[no-untyped-def]
        seen.append(backend["type"])
        return MockComfyClient(cost_usd=0.5)

    _, out = _run(conn, queue, factory)
    assert out == "done" and seen == ["runpod_serverless"]


def test_adult_job_never_goes_to_runpod_serverless(client: TestClient, queue: JobQueue, persona_id: str):  # type: ignore[no-untyped-def]
    add_backend(client, "rp-serverless", "runpod_serverless")
    r = client.post("/api/jobs", json=job_body(persona_id, content_rating="adult"))
    assert r.json()["status"] == "blocked" and queue.size() == 0
    bad = client.post("/api/backends", json={"name": "x", "type": "runpod_serverless",
                                              "endpoint": "e", "adult_allowed": True})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "compliance"
    # También sin pasar por el tipo: un nombre RunPod no puede registrarse como adult.
    bad = client.post("/api/backends", json={"name": "RunPod-eu", "type": "other",
                                              "endpoint": "e", "adult_allowed": True})
    assert bad.status_code == 422


def test_db_rejects_negative_cost(client: TestClient, db_url: str, persona_id: str):
    add_backend(client)
    with psycopg.connect(db_url) as c, pytest.raises(psycopg.errors.CheckViolation):
        c.execute("INSERT INTO jobs (persona_id,type,prompt,seed,workflow_name,status,cost_usd)"
                  " VALUES (%s,'image','p',1,'w','blocked',-1)", (persona_id,))
