"""Paso 1 (MH-217/MH-208): prueba de conexión con RunPod, tope duro 0,50 USD.

    python -m core.backends.step1 --image <imagen-comfyui>                 # simulacro (mock)
    python -m core.backends.step1 --image <imagen-comfyui> --execute --owner-approved

Sin --execute no se contacta a RunPod. Con --execute hace falta RUNPOD_API_KEY en el entorno
del proceso (la carga el dueño; este código no lee archivos de variables ni imprime la clave)
y --owner-approved. Flujo: crear pod 4090 (sin volumen) → esperar ComfyUI → 1 imagen SFW de
Ariana por el Compliance Gate → bajarla → terminar el pod → consultar el gasto a RunPod.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from core.backends import RunPodPodBackend
from core.backends.factory import build_runpod_backend
from core.backends.runpod_graphql import RunPodGraphQLApi
from core.backends.runpod_lifecycle import HARD_CAP_USD, RunPodApi, run_pod_with_cap
from core.comfy import load_workflow
from core.compliance.gate import JobRequest

# Descriptor fijo vigente (MH-208 / PERSONA.md): adulta, SFW. Una sola escena neutra.
DESCRIPTOR = (
    "pers0na_ai, adult woman in her late twenties, oval face, warm tan skin, "
    "dark brown almond eyes, small mole under left eye, long wavy dark chestnut hair, "
    "athletic slim build, balanced proportions, medium bust, medium rounded hips"
)
SCENE = "standing at a sunny cafe terrace, wearing a white linen shirt and jeans, candid smile"
PROMPT = f"{DESCRIPTOR}, {SCENE}, natural light, photorealistic"
JOB = JobRequest("sfw", PROMPT, apparent_age_min=28)
PROXY = "https://{pod_id}-8188.proxy.runpod.net"  # convención del proxy HTTP de RunPod


def _workflow() -> dict[str, Any]:
    return load_workflow("image_sfw_v1", {"Positive": {"text": PROMPT}, "Sampler": {"seed": 7}})


def dry_run(out: Path) -> dict[str, Any]:
    """Mismo flujo del Gate y del workflow, contra el mock: no sale a la red."""
    b = build_runpod_backend("runpod_pod", "step1-mock", "mock://", {})
    _, data = b.run_workflow(_workflow(), JOB)
    out.mkdir(parents=True, exist_ok=True)
    return {"mode": "dry-run", "mock": True, "images": len(data), "spent_usd": 0.0}


def _wait_comfy(url: str, timeout_s: float, poll_s: float = 5.0) -> None:
    end = time.monotonic() + timeout_s
    with httpx.Client(base_url=url, timeout=10.0) as c:
        while time.monotonic() < end:
            try:
                if c.get("/system_stats").status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(poll_s)
    raise TimeoutError("ComfyUI no respondió dentro del tiempo permitido")


def execute(api: RunPodApi, image: str, out: Path) -> dict[str, Any]:
    started = datetime.now(UTC)

    def work(pod_id: str, remaining: float) -> int:
        url = PROXY.format(pod_id=pod_id)
        t0 = time.monotonic()
        _wait_comfy(url, remaining)
        left = remaining - (time.monotonic() - t0)
        backend = RunPodPodBackend("step1", url, client=httpx.Client(base_url=url, timeout=30.0))
        backend._client.timeout = max(1.0, left)  # no puede pasar del tope duro
        _, images = backend.run_workflow(_workflow(), JOB)  # el Gate corre antes del POST
        out.mkdir(parents=True, exist_ok=True)
        for i, data in enumerate(images):
            (out / f"step1_{i}.png").write_bytes(data)  # prueba técnica: no es asset aprobado
        return len(images)

    balance_before = _balance(api)  # el pod se termina SIEMPRE dentro de run_pod_with_cap (finally)
    rep = run_pod_with_cap(api, name="step1-conexion", image=image, work=work)
    balance_after = _balance(api)
    billing: Any = None
    try:  # gasto real según el proveedor (formato del endpoint sin verificar: se imprime crudo)
        end = datetime.now(UTC) + timedelta(minutes=5)
        billing = api.billing_pods(started.isoformat(), end.isoformat())
    except Exception as e:  # noqa: BLE001 - el gasto real es informativo, no debe tumbar el informe
        billing = f"no disponible: {type(e).__name__}"
    return {
        "mode": "execute",
        "pod_id": rep.pod_id,
        "images": rep.result,
        "terminated": rep.terminated,
        "orphans_terminated": rep.orphans_terminated,
        "capped": rep.capped,
        "estimated_usd": round(rep.estimated_usd, 4),
        "seconds": round(rep.seconds, 1),
        "errors": rep.errors,
        "provider_billing": billing,
        "balance_before": balance_before,
        "balance_after": balance_after,
        "cap_usd": HARD_CAP_USD,
    }


# Decisión del dueño (MH-294): la integración con RunPod va SOLO por GraphQL (api.runpod.io/graphql).
FACTORIES: dict[str, Callable[[str], RunPodApi]] = {"graphql": RunPodGraphQLApi}


def check_auth(env: Mapping[str, str], api_factory: Callable[[str], RunPodApi]) -> int:
    """Prueba de autenticación SOLO LECTURA: lista pods (+ saldo si el cliente lo da). Nunca la clave."""
    key = (env.get("RUNPOD_API_KEY") or "").strip()
    if not key:
        print("RUNPOD_API_KEY vacía en el entorno: no se llama a RunPod.", file=sys.stderr)
        return 2
    try:
        api = api_factory(key)
        pods = api.list_pods()
    except Exception as e:  # noqa: BLE001 - se informa el tipo/estado, nunca cabeceras ni clave
        print(json.dumps({"auth_ok": False, "error": str(e)[:200]}))
        return 1
    res: dict[str, Any] = {"auth_ok": True, "pods": len(pods), "pod_names": [p.get("name") for p in pods]}
    res["balance"] = _balance(api)
    print(json.dumps(res))
    return 0


def _balance(api: RunPodApi) -> Any:
    """Saldo antes/después para medir el gasto real (solo GraphQL); None si no está disponible."""
    fn = getattr(api, "balance", None)
    if fn is None:
        return None
    try:
        return fn()
    except Exception as e:  # noqa: BLE001 - informativo
        return f"no disponible: {type(e).__name__}"


def main(
    argv: Sequence[str],
    env: Mapping[str, str],
    api_factory: Callable[[str], RunPodApi] | None = None,
) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
    p.add_argument("--image", default="", help="imagen de contenedor con ComfyUI (la elige Coulson)")
    p.add_argument("--out", default="step1_out")
    p.add_argument("--execute", action="store_true")
    p.add_argument("--owner-approved", action="store_true")
    p.add_argument("--check-auth", action="store_true",
                   help="solo lectura: lista pods (y saldo) para probar la clave; no crea nada ni gasta")
    p.add_argument("--api", choices=sorted(FACTORIES), default="graphql",
                   help="solo graphql (https://api.runpod.io/graphql); REST no se usa")
    a = p.parse_args(list(argv))
    out = Path(a.out)
    api_factory = api_factory or FACTORIES[a.api]
    if a.check_auth:
        return check_auth(env, api_factory)
    if not a.image:
        p.error("--image es obligatorio (salvo con --check-auth)")
    if not a.execute:
        print(json.dumps(dry_run(out)))
        return 0
    if not a.owner_approved:
        print("Falta --owner-approved: el dueño debe aprobar el gasto (tope 0,50 USD).", file=sys.stderr)
        return 2
    key = (env.get("RUNPOD_API_KEY") or "").strip()
    if not key:
        print("RUNPOD_API_KEY vacía en el entorno: no se ejecuta (usa el simulacro).", file=sys.stderr)
        return 2
    report = execute(api_factory(key), a.image, out)
    print(json.dumps(report, default=str))
    return 0 if report["terminated"] and not report["errors"] else 1


if __name__ == "__main__":  # pragma: no cover
    import os

    sys.exit(main(sys.argv[1:], os.environ))
