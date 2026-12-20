from __future__ import annotations

import psycopg
import pytest
from fastapi.testclient import TestClient


@pytest.mark.parametrize(
    "endpoint", ["https://abc-8188.proxy.runpod.net", "https://API.RunPod.ai/v2/x"]
)
def test_api_rejects_adult_backend_with_runpod_endpoint(client: TestClient, endpoint: str):  # type: ignore[no-untyped-def]
    r = client.post("/api/backends", json={"name": "innocuo", "type": "other",
                                           "endpoint": endpoint, "adult_allowed": True})
    assert r.status_code == 422 and r.json()["error"]["code"] == "compliance"


def test_db_rejects_adult_backend_with_runpod_endpoint(client: TestClient, db_url: str):  # type: ignore[no-untyped-def]
    with psycopg.connect(db_url) as c, pytest.raises(psycopg.errors.CheckViolation):
        c.execute("INSERT INTO backends (name,type,endpoint,adult_allowed,active)"
                  " VALUES ('x','other','https://z.proxy.RUNPOD.net',true,true)")
