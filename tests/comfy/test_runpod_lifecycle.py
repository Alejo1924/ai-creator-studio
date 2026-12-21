"""Tope duro y apagado del pod (Paso 1). Todo con MockTransport y reloj falso: sin red."""
from typing import Any

import httpx
import pytest

from core.backends.runpod_lifecycle import RunPodApi, run_pod_with_cap


class Fake:
    def __init__(self, statuses: list[str], cost: Any = 0.89, no_id: bool = False) -> None:
        self.no_id = no_id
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
            if self.no_id:
                return httpx.Response(201, json={"status": "PROVISIONING"})
            return httpx.Response(201, json={"id": "pod1", "cost": self.cost, "status": "PROVISIONING"})
        if req.method == "DELETE":
            self.deleted = True
            return httpx.Response(204)
        if req.url.path == "/pods":  # listado
            return httpx.Response(
                200, json=[{"id": "orf1", "name": "step1"}, {"id": "otro", "name": "ajeno"}]
            )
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


def test_create_without_id_terminates_orphans_by_name() -> None:
    f = Fake(["RUNNING"], no_id=True)
    rep = _run(f, lambda *_: "no")
    assert rep.result is None and rep.orphans_terminated == ["orf1"]  # no toca pods ajenos
    assert any("CREATE_WITHOUT_ID" in e for e in rep.errors)
    assert "DELETE /pods/orf1" in f.log and "DELETE /pods/otro" not in f.log
    assert rep.estimated_usd >= 0 and rep.cost_per_hr > 0  # tarifa conservadora, no 0


def test_unknown_cost_uses_conservative_rate_and_short_wait() -> None:
    f = Fake(["RUNNING"], cost=None)
    rep = _run(f, lambda *_: "no", poll_s=30)  # espera máxima 120 s, no 600
    assert rep.seconds <= 150 and rep.terminated
    assert rep.cost_per_hr == 1.34 and rep.estimated_usd > 0  # nunca 0 engañoso


def test_cap_above_step1_limit_rejected_before_any_call() -> None:
    f = Fake(["RUNNING"])
    with pytest.raises(ValueError):
        _run(f, lambda *_: None, hard_cap_usd=3.0)
    assert f.log == []


def test_higher_cap_needs_explicit_ceiling() -> None:
    f = Fake(["RUNNING"])
    with pytest.raises(ValueError):
        _run(f, lambda *_: None, hard_cap_usd=2.5)  # sin ceiling explícito: no sube
    assert f.log == []
    rep = _run(f, lambda *_: "ok", hard_cap_usd=2.5, ceiling_usd=2.5)
    assert rep.result == "ok" and rep.terminated


def test_empty_key_rejected_and_repr_hides_it() -> None:
    with pytest.raises(ValueError):
        RunPodApi("")
    assert "secret" not in repr(RunPodApi("secret", client=httpx.Client()))
