"""Tope duro y apagado del pod (Paso 1). Todo con MockTransport y reloj falso: sin red."""
from typing import Any

import httpx
import pytest

from core.backends.runpod_lifecycle import RunPodApi, run_pod_with_cap


class Fake:
    def __init__(self, statuses: list[str], cost: Any = 0.89) -> None:
        self.statuses = statuses
        self.cost = cost
        self.log: list[str] = []
        self.deleted = False
        self.t = 0.0

    def handler(self, req: httpx.Request) -> httpx.Response:
        self.log.append(f"{req.method} {req.url.path}")
        if req.method == "POST":
            body = req.read().decode()
            assert "volume" not in body and "mounts" not in body  # sin volumen
            return httpx.Response(201, json={"id": "pod1", "cost": self.cost, "status": "PROVISIONING"})
        if req.method == "DELETE":
            self.deleted = True
            return httpx.Response(204)
        if self.deleted:
            return httpx.Response(404)
        st = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        return httpx.Response(200, json={"id": "pod1", "status": st, "cost": self.cost})

    def api(self) -> RunPodApi:
        c = httpx.Client(transport=httpx.MockTransport(self.handler), base_url="http://r")
        return RunPodApi("k", client=c)

    def clock(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s


def _run(f: Fake, work: Any, **kw: Any) -> Any:
    return run_pod_with_cap(
        f.api(), name="step1", image="img", work=work, clock=f.clock, sleep=f.sleep, **kw
    )


def test_happy_path_terminates_and_estimates() -> None:
    f = Fake(["PROVISIONING", "RUNNING"])

    def work(pod_id: str, remaining: float) -> str:
        f.t += 300  # 5 min de uso
        assert pod_id == "pod1" and remaining > 0
        return "ok"

    rep = _run(f, work, poll_s=5)
    assert rep.result == "ok" and rep.terminated and not rep.errors and not rep.capped
    assert rep.estimated_usd < 0.5 and f.deleted
    assert "DELETE /pods/pod1" in f.log


def test_work_exceeding_cap_terminates_and_flags() -> None:
    f = Fake(["RUNNING"])

    def work(pod_id: str, remaining: float) -> None:
        f.t += remaining + 1  # el trabajo consume todo el tiempo permitido
        raise TimeoutError("timeout")

    rep = _run(f, work)
    assert rep.capped and rep.terminated and f.deleted
    assert rep.estimated_usd >= 0.5 - 0.01
    assert "HardCapReached" in rep.errors[0]


def test_cap_during_boot_terminates() -> None:
    f = Fake(["PROVISIONING"])
    rep = _run(f, lambda *_: "no", poll_s=500)
    assert rep.capped and rep.terminated and rep.result is None


def test_cost_not_reported_aborts_and_terminates() -> None:
    f = Fake(["RUNNING"], cost=None)
    rep = _run(f, lambda *_: "no", poll_s=100, boot_timeout_s=250)
    assert rep.terminated and rep.result is None and rep.errors


def test_other_error_still_terminates() -> None:
    f = Fake(["RUNNING"])

    def boom(*_: Any) -> None:
        raise RuntimeError("falló ComfyUI")

    rep = _run(f, boom)
    assert rep.terminated and not rep.capped and "falló ComfyUI" in rep.errors[0]


def test_cap_above_step1_limit_rejected_before_any_call() -> None:
    f = Fake(["RUNNING"])
    with pytest.raises(ValueError):
        _run(f, lambda *_: None, hard_cap_usd=3.0)
    assert f.log == []


def test_empty_key_rejected_and_repr_hides_it() -> None:
    with pytest.raises(ValueError):
        RunPodApi("")
    assert "secret" not in repr(RunPodApi("secret", client=httpx.Client()))
