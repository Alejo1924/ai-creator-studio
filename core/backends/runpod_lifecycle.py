"""Ciclo de vida de un pod RunPod para pruebas con tope duro de gasto (Paso 1, MH-217).

API REST de RunPod (leída del OpenAPI público https://api.runpod.io/v2/openapi.json el
2026-12-20): POST /v2/pods, GET /v2/pods/{id}, DELETE /v2/pods/{id} (termina y borra),
GET /v2/billing/pods. Campos NO verificados en su totalidad (puertos/env de la petición de
creación y el formato de /billing): el runbook exige revisar el OpenAPI antes de ejecutar.
La clave solo vive en las cabeceras del cliente httpx; nunca se imprime ni se guarda.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

BASE_URL = "https://api.runpod.io/v2"
GPU_4090 = "NVIDIA GeForce RTX 4090"
HARD_CAP_USD = 0.50


class HardCapReached(RuntimeError):
    """El gasto estimado alcanzó el tope duro: el pod se termina."""


class RunPodApi:
    def __init__(
        self, api_key: str, *, base_url: str = BASE_URL, client: httpx.Client | None = None
    ) -> None:
        if not api_key:
            raise ValueError("RUNPOD_API_KEY vacía: usa el mock (build_runpod_backend)")
        self._http = client or httpx.Client(
            base_url=base_url, headers={"Authorization": f"Bearer {api_key}"}, timeout=30.0
        )

    def __repr__(self) -> str:
        return "RunPodApi()"

    def create_pod(
        self, name: str, image: str, *, disk_gb: int = 20, ports: list[str] | None = None
    ) -> dict[str, Any]:
        # Sin volumen persistente: al terminar el pod no queda nada cobrando.
        body: dict[str, Any] = {
            "name": name,
            "image": image,
            "gpu": {"id": GPU_4090, "count": 1},
            "disk": disk_gb,
            "ports": ports or ["8188/http"],
        }
        r = self._http.post("/pods", json=body)
        if r.status_code not in (200, 201):
            raise RuntimeError(f"crear pod falló: {r.status_code} {r.text[:200]}")
        data: dict[str, Any] = r.json()
        return data

    def get_pod(self, pod_id: str) -> dict[str, Any] | None:
        r = self._http.get(f"/pods/{pod_id}")
        if r.status_code == 404:
            return None
        if r.status_code != 200:
            raise RuntimeError(f"consultar pod falló: {r.status_code}")
        data: dict[str, Any] = r.json()
        return data

    def delete_pod(self, pod_id: str) -> None:
        r = self._http.delete(f"/pods/{pod_id}")
        if r.status_code not in (200, 202, 204, 404):
            raise RuntimeError(f"terminar pod falló: {r.status_code}")

    def billing_pods(self, start_iso: str, end_iso: str) -> Any:
        r = self._http.get("/billing/pods", params={"startTime": start_iso, "endTime": end_iso})
        if r.status_code != 200:
            raise RuntimeError(f"consultar gasto falló: {r.status_code}")
        return r.json()


@dataclass
class Step1Report:
    pod_id: str = ""
    cost_per_hr: float = 0.0
    seconds: float = 0.0
    estimated_usd: float = 0.0
    terminated: bool = False
    capped: bool = False
    result: Any = None
    errors: list[str] = field(default_factory=list)


def run_pod_with_cap(
    api: RunPodApi,
    *,
    name: str,
    image: str,
    work: Callable[[str, float], Any],
    hard_cap_usd: float = HARD_CAP_USD,
    poll_s: float = 5.0,
    boot_timeout_s: float = 600.0,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> Step1Report:
    """Crea el pod, ejecuta `work(pod_id, remaining_seconds)` y SIEMPRE lo termina.

    El gasto se estima como cost($/h) × tiempo desde la creación. Al alcanzar `hard_cap_usd`
    se termina el pod (DELETE) y el informe queda con capped=True (HardCapReached en errors);
    el tiempo restante se pasa a
    `work` como timeout para que no pueda sobrepasar el tope.
    """
    if not 0 < hard_cap_usd <= HARD_CAP_USD:
        raise ValueError(f"el tope duro del Paso 1 debe estar en (0, {HARD_CAP_USD}] USD")
    rep = Step1Report()
    start = clock()
    pod = api.create_pod(name, image)
    rep.pod_id = str(pod.get("id", ""))
    if not rep.pod_id:
        raise RuntimeError("respuesta de creación sin id: no se puede garantizar el apagado")
    try:
        cost = pod.get("cost")
        while not isinstance(cost, (int, float)) or cost <= 0:  # coste/h aún no informado
            if clock() - start > boot_timeout_s:
                raise RuntimeError("RunPod no informó el costo por hora: se aborta y se termina")
            sleep(poll_s)
            cost = (api.get_pod(rep.pod_id) or {}).get("cost")
        rep.cost_per_hr = float(cost)
        cap_seconds = hard_cap_usd / rep.cost_per_hr * 3600.0

        def remaining() -> float:
            return cap_seconds - (clock() - start)

        while True:
            info = api.get_pod(rep.pod_id) or {}
            if info.get("status") == "RUNNING":
                break
            if info.get("status") in ("ERROR", "TERMINATED", "EXITED"):
                raise RuntimeError(f"el pod terminó en estado {info.get('status')}")
            if remaining() <= 0:
                rep.capped = True
                raise HardCapReached(f"tope duro de {hard_cap_usd} USD alcanzado en el arranque")
            sleep(poll_s)
        rem = remaining()
        if rem <= 0:
            rep.capped = True
            raise HardCapReached(f"tope duro de {hard_cap_usd} USD alcanzado")
        try:
            rep.result = work(rep.pod_id, rem)
        except Exception as e:
            if remaining() <= 0:
                rep.capped = True
                raise HardCapReached(f"tope duro de {hard_cap_usd} USD alcanzado") from e
            raise
    except Exception as e:  # noqa: BLE001 - se registra en el informe; el pod se termina abajo
        rep.errors.append(f"{type(e).__name__}: {e}")
    finally:
        rep.seconds = clock() - start
        rep.estimated_usd = rep.cost_per_hr * rep.seconds / 3600.0
        try:
            api.delete_pod(rep.pod_id)
            after = api.get_pod(rep.pod_id)
            rep.terminated = after is None or after.get("status") in ("TERMINATED", "EXITED")
        except Exception as e:  # noqa: BLE001 - hay que apagar a mano
            rep.errors.append(f"TERMINATE_FAILED: {type(e).__name__}")
    return rep
