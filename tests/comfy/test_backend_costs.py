"""Costo por job de RunPod (MH-217). Las tarifas de estos tests son valores de prueba."""
import base64
from typing import Any

import httpx
import pytest

from core.backends import RunPodPodBackend, RunPodServerlessBackend
from core.backends.cost import CostCapExceeded, JobCost, Rate, compute_cost
from core.comfy import ComfyError, load_workflow
from core.compliance.gate import JobRequest
from tests.comfy.test_comfy_backends import mock_comfy

SFW = JobRequest("sfw", "a woman reading a book in a cafe", apparent_age_min=25)
BAD = JobRequest("sfw", "a girl, child face", apparent_age_min=25)


def test_compute_cost_with_and_without_rate() -> None:
    c = compute_cost("b", "runpod_pod", 1800, Rate(1.0, verified=True))
    assert c.usd == pytest.approx(0.5) and c.rate_verified
    n = compute_cost("b", "runpod_pod", 1800, Rate())
    assert n.usd is None and n.as_audit()["cost_usd"] is None  # sin tarifa no se inventa
    with pytest.raises(ValueError):
        Rate(-1.0)


def test_pod_records_cost_and_sink() -> None:
    sunk: list[JobCost] = []
    b = RunPodPodBackend(
        "pod4090", "http://c", client=mock_comfy(), rate=Rate(0.5), cost_sink=sunk.append
    )
    b.run_workflow(load_workflow("image_sfw_v1"), SFW)
    assert b.last_cost is not None and sunk == [b.last_cost]
    assert b.last_cost.backend_type == "runpod_pod" and b.last_cost.usd is not None
    assert b.last_cost.as_audit()["rate_verified"] is False


def test_serverless_cost_from_execution_time() -> None:
    def h(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/run":
            return httpx.Response(200, json={"id": "j"})
        out = {"images": [{"data": base64.b64encode(b"X").decode()}]}
        return httpx.Response(
            200, json={"status": "COMPLETED", "output": out, "executionTime": 3600000}
        )

    c = httpx.Client(transport=httpx.MockTransport(h), base_url="http://s")
    b = RunPodServerlessBackend("sl", "http://s", client=c, poll_interval=0, rate=Rate(2.0))
    b.run_workflow(load_workflow("image_sfw_v1"), SFW)
    assert b.last_cost is not None and b.last_cost.usd == pytest.approx(2.0)


def test_serverless_cap_cancels_and_raises() -> None:
    paths: list[str] = []

    def h(req: httpx.Request) -> httpx.Response:
        paths.append(req.url.path)
        if req.url.path == "/run":
            return httpx.Response(200, json={"id": "j"})
        return httpx.Response(200, json={"status": "IN_PROGRESS"})

    c = httpx.Client(transport=httpx.MockTransport(h), base_url="http://s")
    b = RunPodServerlessBackend(
        "sl", "http://s", client=c, poll_interval=0, rate=Rate(3600.0), max_cost_usd=0.0001
    )
    with pytest.raises(CostCapExceeded):
        b.run_workflow(load_workflow("image_sfw_v1"), SFW)
    assert "/cancel/j" in paths and b.last_cost is not None


def test_pod_cap_raises_cost_cap_exceeded() -> None:
    def h(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/prompt":
            return httpx.Response(200, json={"prompt_id": "p1"})
        return httpx.Response(200, json={})  # nunca completa

    c = httpx.Client(transport=httpx.MockTransport(h), base_url="http://c")
    b = RunPodPodBackend("pod", "http://c", client=c, rate=Rate(3600.0), max_cost_usd=0.00001)
    b._client.poll_interval = 0.01
    with pytest.raises(CostCapExceeded):
        b.run_workflow(load_workflow("image_sfw_v1"), SFW)


def test_no_cap_without_rate() -> None:
    from core.backends.cost import max_seconds

    assert max_seconds(None, 3.0) is None and max_seconds(0.8, None) is None
    assert max_seconds(0.8, 3.0) == pytest.approx(13500.0)


def test_blocked_job_no_post_and_adult_false() -> None:
    calls: list[str] = []
    b: Any = RunPodPodBackend("pod", "http://c", client=mock_comfy(calls), rate=Rate(0.5))
    with pytest.raises(ComfyError):
        b.run_workflow(load_workflow("image_sfw_v1"), BAD)
    assert calls == [] and b.adult_allowed is False
    with pytest.raises(ValueError):
        RunPodServerlessBackend("s", "http://x", adult_allowed=True, rate=Rate(1.0))
