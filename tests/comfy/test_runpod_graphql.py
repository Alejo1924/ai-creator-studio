"""Cliente GraphQL de RunPod: todo con MockTransport y reloj falso, sin red ni clave real."""
import json
from typing import Any

import httpx
import pytest

from core.backends import step1
from core.backends.runpod_graphql import RunPodGraphQLApi
from core.backends.runpod_lifecycle import run_pod_with_cap


class Gql:
    def __init__(self, cost: Any = 0.89) -> None:
        self.cost = cost
        self.queries: list[str] = []
        self.hosts: list[tuple[str, str]] = []
        self.auth: list[str] = []
        self.terminated = False
        self.t = 0.0

    def handler(self, req: httpx.Request) -> httpx.Response:
        self.hosts.append((req.url.host, req.url.path))
        self.auth.append(req.headers.get("authorization", ""))
        assert "api_key" not in str(req.url)  # la clave nunca va en la URL
        q = json.loads(req.read())["query"]
        self.queries.append(q)
        if "podFindAndDeployOnDemand" in q:
            return httpx.Response(200, json={"data": {"podFindAndDeployOnDemand": {
                "id": "pod1", "costPerHr": self.cost, "desiredStatus": "RUNNING"}}})
        if "podTerminate" in q:
            self.terminated = True
            return httpx.Response(200, json={"data": {"podTerminate": None}})
        if "myself { pods" in q:
            return httpx.Response(200, json={"data": {"myself": {"pods": [
                {"id": "orf1", "name": "step1-conexion"}, {"id": "otro", "name": "ajeno"}]}}})
        if "clientBalance" in q:
            return httpx.Response(200, json={"data": {"myself": {
                "clientBalance": 9.5, "currentSpendPerHr": 0.0}}})
        if "pod(input" in q:
            if self.terminated:
                return httpx.Response(200, json={"data": {"pod": None}})
            return httpx.Response(200, json={"data": {"pod": {
                "id": "pod1", "desiredStatus": "RUNNING", "costPerHr": self.cost,
                "runtime": {"uptimeInSeconds": 5}}}})
        return httpx.Response(200, json={"errors": [{"message": "desconocida"}]})

    def api(self, key: str = "k") -> RunPodGraphQLApi:
        c = httpx.Client(transport=httpx.MockTransport(self.handler), base_url="https://api.runpod.io",
                         headers={"Authorization": f"Bearer {key}"})
        return RunPodGraphQLApi(key, client=c)


def test_create_get_terminate_use_documented_host_and_mutations() -> None:
    g = Gql()
    api = g.api("SECRETO123")
    pod = api.create_pod("step1-conexion", "acs/comfyui:1")
    assert pod["id"] == "pod1" and pod["cost"] == 0.89
    assert api.get_pod("pod1") == {"id": "pod1", "status": "RUNNING", "cost": 0.89}
    api.delete_pod("pod1")
    assert api.get_pod("pod1") is None
    assert {h for h in g.hosts} == {("api.runpod.io", "/graphql")}
    create_q = g.queries[0]
    assert "NVIDIA GeForce RTX 4090" in create_q and "volumeInGb: 0" in create_q
    assert "podTerminate" in g.queries[2]
    assert all(a == "Bearer SECRETO123" for a in g.auth)
    assert "SECRETO123" not in repr(api)


def test_full_flow_terminates_pod_and_honors_cap() -> None:
    g = Gql()

    def clock() -> float:
        return g.t

    def sleep(s: float) -> None:
        g.t += s

    def work(pod_id: str, remaining: float) -> str:
        g.t += remaining + 1  # consume todo el tiempo permitido
        raise TimeoutError("timeout")

    rep = run_pod_with_cap(g.api(), name="step1-conexion", image="img", work=work,
                           clock=clock, sleep=sleep)
    assert rep.capped and rep.terminated and g.terminated
    assert rep.estimated_usd >= 0.49


def test_terminate_by_name_only_touches_matching_pods() -> None:
    g = Gql()
    assert g.api().terminate_by_name("step1-conexion") == ["orf1"]
    assert sum("podTerminate" in q for q in g.queries) == 1
    assert 'podId: "orf1"' in g.queries[-1]


def test_balance_and_billing_snapshot() -> None:
    g = Gql()
    assert g.api().balance() == {"clientBalance": 9.5, "currentSpendPerHr": 0.0}
    assert g.api().billing_pods("a", "b")["clientBalance"] == 9.5


def test_graphql_errors_and_http_errors_raise_without_key() -> None:
    c = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, json={"errors": [{"message": "Unauthorized"}]})),
        base_url="https://api.runpod.io")
    with pytest.raises(RuntimeError, match="Unauthorized"):
        RunPodGraphQLApi("k", client=c).list_pods()
    c2 = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401)),
                      base_url="https://api.runpod.io")
    with pytest.raises(RuntimeError, match="401"):
        RunPodGraphQLApi("k", client=c2).list_pods()


def test_inputs_cannot_inject_graphql() -> None:
    api = Gql().api()
    for bad in ('x"}) { podTerminate', "a b", "", "x" * 100):
        with pytest.raises(ValueError):
            api.get_pod(bad)
        with pytest.raises(ValueError):
            api.delete_pod(bad)
    with pytest.raises(ValueError):
        api.create_pod("n", 'img" }) { id } mutation { x')


def test_check_auth_graphql_read_only(capsys: pytest.CaptureFixture[str]) -> None:
    g = Gql()
    assert step1.main(["--check-auth"], {"RUNPOD_API_KEY": "SECRETO123"}, lambda k: g.api(k)) == 0
    out = capsys.readouterr()
    assert "SECRETO123" not in out.out + out.err
    assert '"auth_ok": true' in out.out and "9.5" in out.out
    assert not any("mutation" in q for q in g.queries)  # solo lecturas
    assert step1.main(["--check-auth"], {}) == 2  # sin clave no llama a RunPod


def test_step1_uses_only_graphql() -> None:
    assert step1.FACTORIES == {"graphql": RunPodGraphQLApi}
    with pytest.raises(SystemExit):  # argparse rechaza --api rest
        step1.main(["--api", "rest", "--check-auth"], {"RUNPOD_API_KEY": "k"})


def test_step1_execute_reports_balance_before_after(tmp_path: Any) -> None:
    g = Gql()

    def fake_run(api: Any, **kw: Any) -> Any:
        from core.backends.runpod_lifecycle import Step1Report

        return Step1Report(pod_id="pod1", terminated=True, result=1)

    import core.backends.step1 as s

    orig = s.run_pod_with_cap
    s.run_pod_with_cap = fake_run  # type: ignore[assignment]
    try:
        rep = s.execute(g.api(), "img", tmp_path, model_revision="e" * 40)
    finally:
        s.run_pod_with_cap = orig
    assert rep["balance_before"]["clientBalance"] == 9.5 == rep["balance_after"]["clientBalance"]
    assert rep["cap_usd"] == 0.5
