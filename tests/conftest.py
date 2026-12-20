from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import psycopg
import pytest
import redis
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from apps.api.main import create_app
from apps.common.gate import GateOutcome
from apps.common.jobqueue import JobQueue
from apps.common.ports import InMemoryStorage
from tests.mocks.comfy_mock import ComfyMock

FIXTURES = Path(__file__).parent / "fixtures"
MIGRATIONS = sorted((Path(__file__).parent.parent / "db" / "migrations").glob("*.sql"))


def stub_gate(**kw: Any) -> GateOutcome:
    """Doble de prueba del Compliance Gate real (MH-119): bloquea un término de prueba
    y enruta como core.compliance.routing (adult -> solo adult_allowed activo)."""
    if "blocked-term" in str(kw["prompt"]).lower():
        return GateOutcome(False, None, ("término bloqueado",))
    wf = kw.get("workflow") or {}
    if any("faceswap" in str(n.get("class_type", "")).lower() for n in wf.values()):
        return GateOutcome(False, None, ("nodo de face swap prohibido",))
    adult = kw["content_rating"] != "sfw"
    for b in kw["backends"]:
        if b["active"] and (b["adult_allowed"] or not adult):
            return GateOutcome(True, str(b["id"]))
    return GateOutcome(False, None, ("sin backend activo apto para la clasificación",))


@pytest.fixture(autouse=True)
def workflows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    d = tmp_path / "backend_workflows"  # no «workflows»: el guardia infra escanea tmp_path/workflows
    d.mkdir()
    (d / "txt2img_flux.json").write_text('{"1": {"class_type": "KSampler"}}')
    (d / "bad_flow.json").write_text('{"1": {"class_type": "ReActorFaceSwap"}}')
    monkeypatch.setattr("apps.common.service.WORKFLOWS_DIR", d)
    return d


@pytest.fixture()
def db_url() -> str:
    url = os.environ["DATABASE_URL"]
    with psycopg.connect(url, autocommit=True) as c:
        c.execute("DROP SCHEMA public CASCADE")
        c.execute("CREATE SCHEMA public")
        for m in MIGRATIONS:
            c.execute(m.read_text())  # type: ignore[arg-type]
    return url


@pytest.fixture()
def conn(db_url: str):  # type: ignore[no-untyped-def]
    with psycopg.connect(db_url, row_factory=dict_row) as c:
        yield c


@pytest.fixture()
def queue() -> JobQueue:
    r = redis.Redis.from_url(os.environ["REDIS_URL"])
    r.flushdb()
    return JobQueue(r, max_attempts=3, backoff_s=0)


@pytest.fixture()
def storage() -> InMemoryStorage:
    return InMemoryStorage()


@pytest.fixture()
def client(db_url: str, queue: JobQueue, storage: InMemoryStorage) -> TestClient:
    return TestClient(create_app(gate=stub_gate, queue=queue, storage=storage, db_url=db_url,
                                 auth=lambda request: "ana"))


@pytest.fixture()
def persona_id(client: TestClient) -> str:
    r = client.post("/api/personas", json={"name": "P", "lora_trigger": "ohwx", "lora_path": "l.safetensors",
                                       "apparent_age_min": 25})
    assert r.status_code == 201
    return str(r.json()["id"])


def job_body(persona_id: str, **over: object) -> dict[str, object]:
    return {"persona_id": persona_id, "prompt": "a woman drinking coffee at a cafe", "seed": 42,
            "workflow_name": "txt2img_flux", "model": "flux1-dev", **over}


def add_backend(client: TestClient, name: str = "pod", type_: str = "runpod_pod",
                adult: bool = False) -> dict[str, object]:
    r = client.post("/api/backends", json={"name": name, "type": type_, "endpoint": "http://x",
                                       "adult_allowed": adult})
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


@pytest.fixture
def comfy():  # type: ignore[no-untyped-def]
    with ComfyMock() as m:
        yield m


@pytest.fixture
def workflow_sfw() -> Any:
    return json.loads((FIXTURES / "workflow_sfw_image.json").read_text())
