"""Cliente GraphQL de RunPod (https://api.runpod.io/graphql) con la misma interfaz que RunPodApi.

Doc oficial (docs.runpod.io/sdks/graphql/manage-pods, leída el 2026-12-22): mutation
podFindAndDeployOnDemand, query pod(input:{podId}), mutation podTerminate(input:{podId}), query
myself { pods }. AVISO de la propia doc: la API GraphQL está deprecada y se retira a inicios de
2027; para integraciones nuevas recomienda REST v2 (`RunPodApi`).
La doc muestra la clave como `?api_key=` en la URL; aquí va SIEMPRE en la cabecera
`Authorization: Bearer` para que no acabe en URLs, logs ni excepciones (cabecera no verificada en
la doc: si RunPod la rechaza, `--check-auth` lo dirá antes de gastar nada).
NO verificados en la doc: los campos costPerHr/desiredStatus de `pod` y clientBalance/
currentSpendPerHr de `myself` (se usan por el esquema conocido de RunPod).
La clave solo vive en las cabeceras del cliente httpx; nunca se imprime ni se guarda.
"""
from __future__ import annotations

import json
import re
from typing import Any

import httpx

from core.backends.runpod_lifecycle import GPU_4090, RunPodApi

GRAPHQL_BASE = "https://api.runpod.io"
_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_NAME = re.compile(r"[^A-Za-z0-9_.-]")
_IMAGE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_./:@-]{0,255}$")


def _lit(s: str) -> str:
    return json.dumps(s)  # literal de cadena GraphQL válido (escapa comillas)


class RunPodGraphQLApi(RunPodApi):
    def __init__(
        self, api_key: str, *, base_url: str = GRAPHQL_BASE, client: httpx.Client | None = None
    ) -> None:
        super().__init__(api_key, base_url=base_url, client=client)
        self.docker_args = ""  # comando de arranque del pod (lo fija step1; vacío = el de la imagen)

    def __repr__(self) -> str:
        return "RunPodGraphQLApi()"

    def _gql(self, query: str) -> dict[str, Any]:
        r = self._http.post("/graphql", json={"query": query})
        if r.status_code != 200:
            raise RuntimeError(f"GraphQL falló: HTTP {r.status_code}")
        body = r.json()
        if body.get("errors"):
            msg = "; ".join(str(e.get("message", "")) for e in body["errors"])[:200]
            raise RuntimeError(f"GraphQL error: {msg}")
        data: dict[str, Any] = body.get("data") or {}
        return data

    def create_pod(
        self, name: str, image: str, *, disk_gb: int = 20, ports: list[str] | None = None
    ) -> dict[str, Any]:
        if not _IMAGE.match(image):
            raise ValueError("nombre de imagen inválido")
        # Sin volumen persistente (volumeInGb 0): al terminar el pod no queda nada cobrando.
        q = (
            "mutation { podFindAndDeployOnDemand(input: {"
            f"name: {_lit(_NAME.sub('-', name)[:60])}, imageName: {_lit(image)}, "
            f"gpuTypeId: {_lit(GPU_4090)}, gpuCount: 1, cloudType: ALL, "
            f"containerDiskInGb: {int(disk_gb)}, volumeInGb: 0, "
            f"ports: {_lit(','.join(ports or ['8188/http']))}"
            + (f", dockerArgs: {_lit(self.docker_args)}" if self.docker_args else "")
            + "}) { id costPerHr desiredStatus } }"
        )
        pod = self._gql(q).get("podFindAndDeployOnDemand") or {}
        return {"id": pod.get("id"), "cost": pod.get("costPerHr"), "status": "PROVISIONING"}

    def get_pod(self, pod_id: str) -> dict[str, Any] | None:
        if not _ID.match(pod_id):
            raise ValueError("pod_id inválido")
        q = (f"query {{ pod(input: {{podId: {_lit(pod_id)}}}) "
             "{ id desiredStatus costPerHr runtime { uptimeInSeconds } } }")
        pod = self._gql(q).get("pod")
        if not pod:
            return None
        desired = str(pod.get("desiredStatus") or "")
        if desired in ("EXITED", "TERMINATED"):
            status = desired
        elif desired == "RUNNING" and pod.get("runtime"):
            status = "RUNNING"
        else:
            status = "PROVISIONING"
        return {"id": pod.get("id"), "status": status, "cost": pod.get("costPerHr")}

    def delete_pod(self, pod_id: str) -> None:
        if not _ID.match(pod_id):
            raise ValueError("pod_id inválido")
        self._gql(f"mutation {{ podTerminate(input: {{podId: {_lit(pod_id)}}}) }}")

    def list_pods(self) -> list[dict[str, Any]]:
        pods = (self._gql("query { myself { pods { id name } } }").get("myself") or {}).get("pods")
        return [p for p in (pods or []) if isinstance(p, dict)]

    def terminate_by_name(self, name: str) -> list[str]:
        want = _NAME.sub("-", name)[:60]
        ids = [str(p["id"]) for p in self.list_pods() if p.get("name") == want and p.get("id")]
        for pod_id in ids:
            self.delete_pod(pod_id)
        return ids

    def balance(self) -> dict[str, Any]:
        """Saldo y gasto actual (solo lectura). Gasto real de un tramo = saldo antes − saldo después."""
        me = self._gql("query { myself { clientBalance currentSpendPerHr } }").get("myself") or {}
        return {"clientBalance": me.get("clientBalance"),
                "currentSpendPerHr": me.get("currentSpendPerHr")}

    def billing_pods(self, start_iso: str, end_iso: str) -> Any:
        return self.balance()  # GraphQL no tiene el /billing/pods de REST: se informa el saldo
