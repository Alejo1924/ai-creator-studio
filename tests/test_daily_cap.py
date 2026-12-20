from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from apps.common.jobqueue import JobQueue
from apps.common.ports import InMemoryStorage, MockComfyClient, MockWatermarker
from apps.worker.processor import _daily_cap, process_job
from tests.conftest import add_backend, job_body, stub_gate


def _run(conn, queue, comfy):  # type: ignore[no-untyped-def]
    jid = queue.pop()
    return jid, process_job(conn, queue, jid, comfy, MockWatermarker(), InMemoryStorage(),
                            stub_gate)


def _spend(conn, persona_id: str, backend_id: str, cost: float) -> None:  # type: ignore[no-untyped-def]
    conn.execute(
        "INSERT INTO jobs (persona_id,type,prompt,seed,workflow_name,status,backend_id,cost_usd)"
        " VALUES (%s,'image','p',1,'txt2img_flux','done',%s,%s)", (persona_id, backend_id, cost))
    conn.commit()


def test_cap_reached_blocks_runpod_job_with_zero_posts(client: TestClient, conn, queue: JobQueue, persona_id: str, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("RUNPOD_MAX_COST_PER_DAY_USD", "5")
    b = add_backend(client, "rp", "runpod_serverless")
    _spend(conn, persona_id, str(b["id"]), 5.0)
    client.post("/api/jobs", json=job_body(persona_id))
    comfy = MockComfyClient(cost_usd=0.1)
    jid, out = _run(conn, queue, comfy)
    assert out == "blocked" and comfy.calls == []
    err = conn.execute("SELECT error FROM jobs WHERE id=%s", (jid,)).fetchone()["error"]
    assert "tope diario" in err


def test_below_cap_runs_and_accumulates(client: TestClient, conn, queue: JobQueue, persona_id: str, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("RUNPOD_MAX_COST_PER_DAY_USD", "5")
    b = add_backend(client, "rp", "runpod_pod")
    _spend(conn, persona_id, str(b["id"]), 4.9)
    client.post("/api/jobs", json=job_body(persona_id))
    _, out = _run(conn, queue, MockComfyClient(cost_usd=0.2))
    assert out == "done"
    client.post("/api/jobs", json=job_body(persona_id, seed=2))
    comfy = MockComfyClient()
    _, out = _run(conn, queue, comfy)
    assert out == "blocked" and comfy.calls == []  # 5.1 >= 5


def test_yesterdays_spend_does_not_count(client: TestClient, conn, queue: JobQueue, persona_id: str, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("RUNPOD_MAX_COST_PER_DAY_USD", "5")
    b = add_backend(client, "rp", "runpod_pod")
    _spend(conn, persona_id, str(b["id"]), 9.0)
    conn.execute("UPDATE jobs SET created_at = now() - interval '2 days'")
    conn.commit()
    client.post("/api/jobs", json=job_body(persona_id))
    assert _run(conn, queue, MockComfyClient())[1] == "done"


def test_non_runpod_backend_not_capped(client: TestClient, conn, queue: JobQueue, persona_id: str, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("RUNPOD_MAX_COST_PER_DAY_USD", "0")
    add_backend(client, "local", "local")
    client.post("/api/jobs", json=job_body(persona_id))
    assert _run(conn, queue, MockComfyClient())[1] == "done"


@pytest.mark.parametrize("raw,expected", [("", 5.0), ("abc", 5.0), ("-1", 5.0), ("nan", 5.0),
                                          ("inf", 5.0), ("2.5", 2.5), ("0", 0.0)])
def test_cap_parsing_fails_closed(monkeypatch: pytest.MonkeyPatch, raw: str, expected: float) -> None:
    monkeypatch.setenv("RUNPOD_MAX_COST_PER_DAY_USD", raw)
    assert _daily_cap() == expected
