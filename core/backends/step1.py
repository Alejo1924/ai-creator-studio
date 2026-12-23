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
import base64
import hashlib
import json
import re
import shlex
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import yaml

from core.backends import RunPodPodBackend
from core.backends.factory import build_runpod_backend
from core.backends.runpod_graphql import RunPodGraphQLApi
from core.backends.runpod_lifecycle import HARD_CAP_USD, MAX_CAP_USD, RunPodApi, run_pod_with_cap
from core.comfy import load_workflow
from core.compliance.gate import JobRequest
from core.prompts import TEMPLATES_DIR

# Descriptor, estilo realista y negativos: ÚNICA fuente = core/prompts/ariana_images.yaml
# (MH-208 / PERSONA.md): adulta, SFW. Una sola escena neutra, resultado fotográfico.
_IMG = yaml.safe_load((TEMPLATES_DIR / "ariana_images.yaml").read_text(encoding="utf-8"))
DESCRIPTOR = " ".join(str(_IMG["descriptor"]).split())
STYLE = " ".join(str(_IMG["style"]).split())
NEGATIVE = " ".join(str(_IMG["negative"]).split())
SCENE = "standing at a sunny cafe terrace, wearing a white linen shirt and jeans, candid smile"
PROMPT = f"{DESCRIPTOR}, {SCENE}, {STYLE}"
# Sin LoRA todavía (se entrena en el tramo C): checkpoint FLUX fp8 todo-en-uno, vertical 768x1344.
WORKFLOW = "image_sfw_step1_v1"
JOB = JobRequest("sfw", PROMPT, apparent_age_min=28)
PROXY = "https://{pod_id}-8188.proxy.runpod.net"  # convención del proxy HTTP de RunPod


def _workflow() -> dict[str, Any]:
    return load_workflow(
        WORKFLOW,
        {"Positive": {"text": PROMPT}, "Negative": {"text": NEGATIVE}, "Sampler": {"seed": 7}},
    )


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


# --- Nodo de watermark en el arranque del pod (MH-294; revisión de compliance/arquitectura) ---
NODE_DIR = Path(__file__).resolve().parents[2] / "workflows/comfy_nodes/ai_generated_watermark"
NODE_FILES = ("__init__.py", "stamp.py")
NODE_CLASS = "AIGeneratedWatermark"
COMFY_REPO = "https://github.com/comfyanonymous/ComfyUI"
COMFY_TAG = "v0.49.0"  # release verificada 2026-12-22: trae WanImageToVideo, CreateVideo y SaveVideo
MODEL_FILE = "flux1-dev-fp8.safetensors"
MODEL_REPO_URL = "https://huggingface.co/Comfy-Org/flux1-dev/resolve"
_REVISION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
_MOVING_REFS = {"main", "master", "head"}


def check_model_revision(revision: str | None) -> str:
    """HF_MODEL_REVISION es obligatoria y fija (commit o tag): sin valor por defecto ni ramas móviles."""
    rev = (revision or "").strip()
    if not rev:
        raise ValueError("falta HF_MODEL_REVISION (o --hf-model-revision): commit/tag fijo del modelo en "
                         "Hugging Face; no se crea ningún pod")
    if not _REVISION_RE.match(rev) or rev.lower() in _MOVING_REFS:
        raise ValueError("HF_MODEL_REVISION inválida: usa un commit o tag fijo (no main/master/HEAD)")
    return rev


def model_url(revision: str) -> str:
    return f"{MODEL_REPO_URL}/{check_model_revision(revision)}/{MODEL_FILE}"
FORBIDDEN_NODES = re.compile(r"reactor|faceswap|face_swap|instantid|pulid|facefusion|insightface|ipadapter",
                             re.IGNORECASE)
_DIR_RE = re.compile(r"^/[A-Za-z0-9_./-]{1,100}$")


def node_bundle(node_dir: Path | None = None) -> dict[str, dict[str, str]]:
    """Archivos del nodo leídos del repo con su sha256. Si falta alguno: error y NO se crea el pod."""
    bundle: dict[str, dict[str, str]] = {}
    for name in NODE_FILES:
        f = (node_dir or NODE_DIR) / name
        if not f.is_file():
            raise FileNotFoundError(f"falta el nodo de watermark en el repo: {name}")
        raw = f.read_bytes()
        bundle[name] = {"sha256": hashlib.sha256(raw).hexdigest(),
                        "b64": base64.b64encode(raw).decode("ascii")}
    return bundle


def start_command(bundle: dict[str, dict[str, str]], comfy_dir: str = "/workspace/ComfyUI",
                  *, model_revision: str) -> str:
    """Comando de arranque: escribe el nodo (base64), baja el modelo fp8 si falta y lanza ComfyUI."""
    if not _DIR_RE.match(comfy_dir):
        raise ValueError("comfy_dir inválido")
    url = model_url(model_revision)
    nd = f"{comfy_dir}/custom_nodes/ai_generated_watermark"
    ck = f"{comfy_dir}/models/checkpoints"
    steps = [
        # herramientas necesarias: si falta alguna, el pod sale con un mensaje claro (y se apaga)
        "command -v bash curl base64 git python >/dev/null || { echo FALTAN_HERRAMIENTAS; exit 1; }",
        # la imagen base (runpod/pytorch) no trae ComfyUI: versión fija, sin nodos custom de terceros
        f"[ -f {comfy_dir}/main.py ] || git clone --depth 1 --branch {COMFY_TAG} {COMFY_REPO} {comfy_dir}",
        f"pip install -q -r {comfy_dir}/requirements.txt",
        f"mkdir -p {nd} {ck}",
    ]
    steps += [f"echo {b['b64']} | base64 -d > {nd}/{name}" for name, b in bundle.items()]
    steps.append(
        f"[ -f {ck}/{MODEL_FILE} ] || {{ code=$(curl -sSL --retry 3 -o {ck}/{MODEL_FILE} "
        f"-w '%{{http_code}}' {url}); [ \"$code\" = 200 ] || "
        "{ echo DESCARGA_MODELO_FALLO_HTTP_$code; rm -f " + f"{ck}/{MODEL_FILE}" + "; exit 1; }; }"
    )
    steps.append(f"cd {comfy_dir} && exec python main.py --listen 0.0.0.0 --port 8188")
    return "bash -c " + shlex.quote(" && ".join(steps))


def check_pod_nodes(object_info: Mapping[str, Any]) -> None:
    """Exige el nodo de marca cargado y ningún nodo de face swap; si no, error (el pod se apaga)."""
    if NODE_CLASS not in object_info:
        raise RuntimeError(f"{NODE_CLASS} no está cargado en el pod: no se envía ningún prompt")
    bad = sorted(n for n in object_info if FORBIDDEN_NODES.search(str(n)))
    if bad:
        raise RuntimeError("nodos de face swap/referencias presentes en el pod: " + ", ".join(bad[:5]))


def verify_image_marked(raw: Path, marked: Path) -> bool:
    """PNG/JPG/WebP no conservan el metadato comment: la marca se verifica SIEMPRE por píxeles
    con Pillow (mismo tamaño y >= 300 px distintos respecto a la copia sin marca). Falla cerrado."""
    from core.media.image_check import has_image_watermark

    return has_image_watermark(raw, marked)


def mark_and_save(data: bytes, dest: Path, watermarker: Callable[[Path, Path], Any] | None = None) -> None:
    """Guarda SOLO la versión con marca de respaldo (core/media). Nunca deja la copia sin marca.

    La marca se aplica UNA sola vez (MH-315): si la imagen ya sale del workflow con la marca del nodo
    AIGeneratedWatermark (huella de píxeles exacta), se conserva tal cual y NO se vuelve a marcar.
    Si no la trae, se aplica el respaldo y se verifica por píxeles SIEMPRE contra la copia sin marca
    (también con watermarker inyectado: uno que no marque de verdad se rechaza). §7.3."""
    from core.media.stamp_check import has_workflow_stamp
    from core.media.watermark import apply_watermark

    mark = watermarker or (lambda src, out: apply_watermark(src, out))
    tmp = dest.with_name(f".{dest.stem}.raw{dest.suffix}")
    tmp.write_bytes(data)
    try:
        if has_workflow_stamp(tmp):
            tmp.replace(dest)  # ya marcada por el workflow: una sola marca
            if not has_workflow_stamp(dest):
                raise RuntimeError("no se pudo verificar la marca: la imagen se descarta")
            return
        mark(tmp, dest)
        if not verify_image_marked(tmp, dest):
            raise RuntimeError("no se pudo verificar la marca: la imagen se descarta")
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    finally:
        tmp.unlink(missing_ok=True)  # la copia sin marca no se conserva


def execute(
    api: RunPodApi, image: str, out: Path, *, comfy_dir: str = "/workspace/ComfyUI",
    watermarker: Callable[[Path, Path], Any] | None = None, cap_usd: float = HARD_CAP_USD,
    model_revision: str,
) -> dict[str, Any]:
    started = datetime.now(UTC)
    revision = check_model_revision(model_revision)  # sin revisión fija: error antes de crear el pod
    bundle = node_bundle()  # si falta el nodo, aborta aquí: no se crea ningún pod
    if isinstance(api, RunPodGraphQLApi):
        api.docker_args = start_command(bundle, comfy_dir, model_revision=revision)

    def work(pod_id: str, remaining: float) -> int:
        url = PROXY.format(pod_id=pod_id)
        t0 = time.monotonic()
        _wait_comfy(url, remaining)
        with httpx.Client(base_url=url, timeout=60.0) as c:
            info = c.get("/object_info").json()
        check_pod_nodes(info)  # antes de enviar el prompt
        left = remaining - (time.monotonic() - t0)
        backend = RunPodPodBackend("step1", url, client=httpx.Client(base_url=url, timeout=30.0))
        backend._client.timeout = max(1.0, left)  # no puede pasar del tope duro
        _, images = backend.run_workflow(_workflow(), JOB)  # el Gate corre antes del POST
        out.mkdir(parents=True, exist_ok=True)
        for i, data in enumerate(images):
            mark_and_save(data, out / f"step1_{i}.png", watermarker)  # prueba técnica, no asset
        return len(images)

    balance_before = _balance(api)  # el pod se termina SIEMPRE dentro de run_pod_with_cap (finally)
    rep = run_pod_with_cap(api, name="step1-conexion", image=image, work=work,
                           hard_cap_usd=cap_usd)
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
        "cap_usd": cap_usd,
        "node_sha256": {name: b["sha256"] for name, b in bundle.items()},
        "model": MODEL_FILE,
        "model_revision": revision,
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
    p.add_argument("--cap-usd", type=float, default=HARD_CAP_USD,
                   help=f"tope duro en USD (defecto {HARD_CAP_USD}; máx {MAX_CAP_USD}; "
                        f"> {HARD_CAP_USD} exige --owner-approved)")
    p.add_argument("--hf-model-revision", default=None,
                   help="commit/tag fijo del modelo en Hugging Face (o variable HF_MODEL_REVISION); "
                        "obligatorio con --execute, sin valor por defecto")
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
    if not 0 < a.cap_usd <= MAX_CAP_USD:
        print(f"--cap-usd debe estar en (0, {MAX_CAP_USD}] USD.", file=sys.stderr)
        return 2
    if a.cap_usd > HARD_CAP_USD and not a.owner_approved:
        print(f"--cap-usd > {HARD_CAP_USD} exige --owner-approved (aprobación explícita del dueño).",
              file=sys.stderr)
        return 2
    if not a.execute:
        print(json.dumps(dry_run(out)))
        return 0
    if not a.owner_approved:
        print(f"Falta --owner-approved: el dueño debe aprobar el gasto (tope {a.cap_usd} USD).",
              file=sys.stderr)
        return 2
    try:
        revision = check_model_revision(a.hf_model_revision or env.get("HF_MODEL_REVISION"))
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    key = (env.get("RUNPOD_API_KEY") or "").strip()
    if not key:
        print("RUNPOD_API_KEY vacía en el entorno: no se ejecuta (usa el simulacro).", file=sys.stderr)
        return 2
    report = execute(api_factory(key), a.image, out, cap_usd=a.cap_usd, model_revision=revision)
    print(json.dumps(report, default=str))
    return 0 if report["terminated"] and not report["errors"] else 1


if __name__ == "__main__":  # pragma: no cover
    import os

    sys.exit(main(sys.argv[1:], os.environ))
