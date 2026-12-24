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
from dataclasses import dataclass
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


# --- Multivariante A/B (MH-317): N variantes en un solo pod con el workflow v2 ---
VARIANT_WORKFLOW = "image_sfw_step1_v2"  # FluxGuidance + AIGeneratedWatermark obligatorio
GUIDANCE_RANGE = (2.2, 3.0)
MAX_VARIANTS = 4
DEFAULT_VARIANT_COUNT = 4
STOP_MARGIN = 1.25  # se para si lo que queda de tope no alcanza para otra variante (x tiempo medio)
_WF_DIR: Path | None = None  # solo para tests
_VNAME_RE = re.compile(r"^[a-z0-9_]{1,40}$")


@dataclass(frozen=True)
class Variant:
    name: str
    guidance: float
    seed: int = 7  # misma semilla: la comparación A/B varía solo el guidance

    def __post_init__(self) -> None:
        if not _VNAME_RE.match(self.name):
            raise ValueError(f"nombre de variante inválido: {self.name!r}")
        lo, hi = GUIDANCE_RANGE
        if isinstance(self.guidance, bool) or not lo <= float(self.guidance) <= hi:
            raise ValueError(f"guidance fuera de [{lo}, {hi}]: {self.guidance}")
        if isinstance(self.seed, bool) or not 0 <= int(self.seed) < 2**32:
            raise ValueError("seed inválida")


DEFAULT_VARIANTS = (
    Variant("g22", 2.2), Variant("g26", 2.6), Variant("g28", 2.8), Variant("g30", 3.0),
)


def default_variants(n: int) -> list[Variant]:
    if not 1 <= n <= MAX_VARIANTS:
        raise ValueError(f"--variants debe estar entre 1 y {MAX_VARIANTS}")
    return list(DEFAULT_VARIANTS[:n])


def variant_workflow(v: Variant) -> dict[str, Any]:
    """Workflow v2 con los parámetros de la variante; load_workflow valida nodos prohibidos y
    el nodo de marca (la marca no admite params). Sin el archivo v2 falla antes de crear el pod."""
    return load_workflow(
        VARIANT_WORKFLOW,
        {"Positive": {"text": PROMPT}, "Negative": {"text": NEGATIVE},
         "Sampler": {"seed": int(v.seed)}, "Guidance": {"guidance": float(v.guidance)}},
        directory=_WF_DIR,
    )


# --- Dataset (MH-295 tramo A): variaciones SFW v01..v24 de ariana_images.yaml, lotes de 8 ---
DATASET_BATCH_MAX = 8
DEFAULT_GUIDANCE = 2.6  # FluxGuidance fijo salvo que el dueño indique otro (rango GUIDANCE_RANGE)
_VID_RE = re.compile(r"^v(\d{2})$")
_SHA_RE = re.compile(r"^[0-9a-fA-F]{64}$")


@dataclass(frozen=True)
class DatasetItem:
    id: str
    prompt: str
    caption: str
    seed: int


def _dataset_cfg() -> dict[str, Any]:
    cfg = _IMG.get("dataset")
    if not isinstance(cfg, dict) or not cfg.get("variations"):
        raise ValueError("ariana_images.yaml no tiene la sección dataset.variations")
    return cfg


def parse_dataset_ids(spec: str) -> list[str]:
    """Ids del yaml: 'v01-v08', 'v01,v03,v10-v12', 'ref_front,ref_back' o mezclas; sin repetir;
    máximo 8 por lote (un pod). Solo valen ids que existan en dataset.variations (los rangos son
    de ids vNN); cualquier id desconocido falla ANTES de crear el pod."""
    known = {str(v["id"]) for v in _dataset_cfg()["variations"]}
    ids: list[str] = []

    def add(vid: str) -> None:
        if vid not in known or not _VNAME_RE.match(vid):
            raise ValueError(f"variación inexistente o inválida en el yaml: {vid!r}")
        if vid not in ids:
            ids.append(vid)

    for tok in (t.strip() for t in spec.split(",") if t.strip()):
        if tok in known:  # id literal (v01, ref_front, ...)
            add(tok)
            continue
        lo, sep, hi = tok.partition("-")
        m1, m2 = _VID_RE.match(lo), _VID_RE.match(hi)
        if not sep or not m1 or not m2 or int(m2.group(1)) < int(m1.group(1)):
            raise ValueError(f"variación inválida: {tok!r} (usa un id del yaml, p. ej. v01, ref_front, o un rango v01-v08)")
        for n in range(int(m1.group(1)), int(m2.group(1)) + 1):
            add(f"v{n:02d}")
    if not 1 <= len(ids) <= DATASET_BATCH_MAX:
        raise ValueError(f"cada pod admite de 1 a {DATASET_BATCH_MAX} variaciones (lote de {DATASET_BATCH_MAX})")
    return ids


def dataset_items(ids: Sequence[str]) -> list[DatasetItem]:
    """Prompts y captions SOLO del yaml; antes de crear el pod se pasan por la blocklist (el Gate
    vuelve a correr en cada run_workflow)."""
    from core.compliance.blocklist import find_violations

    order = [str(v["id"]) for v in _dataset_cfg()["variations"]]
    by_id = {str(v["id"]): v for v in _dataset_cfg()["variations"]}
    out: list[DatasetItem] = []
    for vid in ids:
        if vid not in by_id or not _VNAME_RE.match(vid):
            raise ValueError(f"variación inexistente o inválida en el yaml: {vid!r}")
        v = by_id[vid]
        prompt, caption = " ".join(str(v["prompt"]).split()), " ".join(str(v["caption"]).split())
        bad = find_violations(prompt) or find_violations(caption)
        if bad:
            raise ValueError(f"{vid}: el prompt/caption no pasa la blocklist; no se crea ningún pod")
        # semilla fija y reproducible: vNN → 1000+NN (igual que antes); otros ids → 5000+posición en el yaml
        seed = 1000 + int(vid[1:]) if _VID_RE.match(vid) else 5000 + order.index(vid)
        out.append(DatasetItem(vid, prompt, caption, seed=seed))
    return out


def dataset_job(item: DatasetItem) -> JobRequest:
    age = int(_dataset_cfg().get("apparent_age_min", 28))
    return JobRequest("sfw", item.prompt, apparent_age_min=max(age, 28))


def dataset_workflow(item: DatasetItem, guidance: float = DEFAULT_GUIDANCE) -> dict[str, Any]:
    lo, hi = GUIDANCE_RANGE
    if isinstance(guidance, bool) or not lo <= float(guidance) <= hi:
        raise ValueError(f"guidance fuera de [{lo}, {hi}]: {guidance}")
    negative = " ".join(str(_dataset_cfg().get("negative", NEGATIVE)).split())
    return load_workflow(
        VARIANT_WORKFLOW,
        {"Positive": {"text": item.prompt}, "Negative": {"text": negative},
         "Sampler": {"seed": item.seed}, "Guidance": {"guidance": float(guidance)}},
        directory=_WF_DIR,
    )


def check_model_sha256(value: str | None) -> str:
    """sha256 ESTRICTO del modelo: obligatorio en el dataset; sin TOFU ni valor por defecto."""
    v = (value or "").strip().lower()
    if not _SHA_RE.match(v):
        raise ValueError("falta FLUX_FP8_SHA256 (64 hex, lo define el dueño): el dataset exige el "
                         "modelo verificado por sha256; no se crea ningún pod")
    return v


def dry_run(out: Path, variants: Sequence[Variant] | None = None,
            dataset: Sequence[DatasetItem] | None = None,
            guidance: float = DEFAULT_GUIDANCE) -> dict[str, Any]:
    """Mismo flujo del Gate y del workflow, contra el mock: no sale a la red."""
    b = build_runpod_backend("runpod_pod", "step1-mock", "mock://", {})
    if dataset:
        n = 0
        for it in dataset:
            _, data = b.run_workflow(dataset_workflow(it, guidance), dataset_job(it))  # Gate por prompt
            n += len(data)
        out.mkdir(parents=True, exist_ok=True)
        return {"mode": "dry-run", "mock": True, "images": n, "spent_usd": 0.0,
                "dataset": [it.id for it in dataset]}
    total = 0
    for wf in [variant_workflow(v) for v in variants] if variants else [_workflow()]:
        _, data = b.run_workflow(wf, JOB)  # cada variante pasa por el Gate
        total += len(data)
    out.mkdir(parents=True, exist_ok=True)
    return {"mode": "dry-run", "mock": True, "images": total, "spent_usd": 0.0,
            "variants": [v.name for v in variants] if variants else None}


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
                  *, model_revision: str, model_sha256: str | None = None) -> str:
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
    if model_sha256 is not None:  # modo estricto: sin coincidencia exacta el pod sale y se apaga
        sha = check_model_sha256(model_sha256)
        steps.append(
            f"[ \"$(sha256sum {ck}/{MODEL_FILE} | cut -d' ' -f1)\" = \"{sha}\" ] || "
            f"{{ echo MODELO_SHA256_NO_COINCIDE; rm -f {ck}/{MODEL_FILE}; exit 1; }}"
        )
        steps.append("echo 'Modelo verificado: sha256 coincide'")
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
    model_revision: str, variants: Sequence[Variant] | None = None,
    dataset: Sequence[DatasetItem] | None = None, guidance: float = DEFAULT_GUIDANCE,
    model_sha256: str | None = None,
) -> dict[str, Any]:
    started = datetime.now(UTC)
    revision = check_model_revision(model_revision)  # sin revisión fija: error antes de crear el pod
    if variants is not None and not 1 <= len(variants) <= MAX_VARIANTS:
        raise ValueError(f"máximo {MAX_VARIANTS} variantes")
    if dataset is not None:
        if variants:
            raise ValueError("--dataset y --variants son excluyentes")
        if not 1 <= len(dataset) <= DATASET_BATCH_MAX:
            raise ValueError(f"cada pod admite de 1 a {DATASET_BATCH_MAX} variaciones")
        model_sha256 = check_model_sha256(model_sha256)  # sha256 estricto obligatorio en el dataset
        if "approved" in {p.lower() for p in out.parts}:
            raise ValueError("las candidatas del dataset no pueden escribirse en approved/")
    # todos los workflows se validan ANTES de crear el pod (nodos prohibidos, marca obligatoria)
    planned = [(v, variant_workflow(v)) for v in variants or ()]
    ds_plan = [(it, dataset_workflow(it, guidance), dataset_job(it)) for it in dataset or ()]
    bundle = node_bundle()  # si falta el nodo, aborta aquí: no se crea ningún pod
    saved: list[dict[str, Any]] = []
    stopped: list[str] = []
    if isinstance(api, RunPodGraphQLApi):
        api.docker_args = start_command(bundle, comfy_dir, model_revision=revision,
                                        model_sha256=model_sha256)

    def _run_dataset(backend: Any, plan: list[tuple[DatasetItem, dict[str, Any], JobRequest]],
                     deadline: float) -> int:
        pend = out / "pending"  # candidatas privadas; NUNCA approved/
        pend.mkdir(parents=True, exist_ok=True)
        written: list[Path] = []
        spent: list[float] = []
        try:
            for it, wf, job in plan:
                left_now = deadline - time.monotonic()
                if spent and left_now < STOP_MARGIN * (sum(spent) / len(spent)):
                    stopped.append(it.id)  # el tope se acerca: se para y se devuelve lo generado
                    continue
                backend._client.timeout = max(1.0, left_now)  # no pasa del tope
                t_v = time.monotonic()
                _, images = backend.run_workflow(wf, job)  # el Gate corre antes de cada POST
                for data in images[:1]:
                    dest = pend / f"{it.id}.png"
                    written.append(dest)
                    mark_and_save(data, dest, watermarker)  # marca única verificada o se descarta
                    cap = dest.with_suffix(".txt")
                    cap.write_text(it.caption + "\n", encoding="utf-8")
                    written.append(cap)
                    saved.append({"id": it.id, "prompt": it.prompt, "caption": it.caption,
                                  "seed": it.seed, "guidance": guidance, "file": f"pending/{dest.name}",
                                  "sha256": hashlib.sha256(dest.read_bytes()).hexdigest()})
                spent.append(time.monotonic() - t_v)
        except Exception:
            for f in written:  # fallo de marca/Gate: no queda nada parcial
                f.unlink(missing_ok=True)
            raise
        (pend / "dataset.json").write_text(json.dumps(
            {"workflow": VARIANT_WORKFLOW, "model": MODEL_FILE, "model_revision": revision,
             "model_sha256": model_sha256, "status": "pending", "images": saved,
             "stopped_by_cap": stopped}, indent=2, ensure_ascii=False), encoding="utf-8")
        return len(saved)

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
        out.mkdir(parents=True, exist_ok=True)
        if ds_plan:
            return _run_dataset(backend, ds_plan, t0 + remaining)
        if not planned:
            _, images = backend.run_workflow(_workflow(), JOB)  # el Gate corre antes del POST
            for i, data in enumerate(images):
                mark_and_save(data, out / f"step1_{i}.png", watermarker)  # prueba técnica, no asset
            return len(images)
        deadline = t0 + remaining
        count = 0
        spent: list[float] = []
        for v, wf in planned:  # cada variante: Gate antes del POST; un fallo de marca aborta todo
            left_now = deadline - time.monotonic()
            if spent and left_now < STOP_MARGIN * (sum(spent) / len(spent)):
                stopped.append(v.name)  # el tope se acerca: se para y se devuelve lo generado
                continue
            backend._client.timeout = max(1.0, left_now)  # no pasa del tope
            t_v = time.monotonic()
            _, images = backend.run_workflow(wf, JOB)
            for i, data in enumerate(images):
                dest = out / f"step1_{v.name}_{i}.png"  # salida privada: nunca approved/
                mark_and_save(data, dest, watermarker)  # marca única verificada (huella/respaldo+píxeles)
                saved.append({"variant": v.name, "guidance": v.guidance, "seed": v.seed,
                              "file": dest.name, "sha256": hashlib.sha256(dest.read_bytes()).hexdigest()})
                count += 1
            spent.append(time.monotonic() - t_v)
        (out / "variants.json").write_text(json.dumps(
            {"workflow": VARIANT_WORKFLOW, "prompt": PROMPT, "model": MODEL_FILE,
             "model_revision": revision, "images": saved, "stopped_by_cap": stopped},
            indent=2), encoding="utf-8")
        return count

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
        "variants": None if dataset else (saved or None),
        "dataset": saved if dataset else None,
        "model_sha256": model_sha256,
        "stopped_by_cap": stopped,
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
    p.add_argument("--variants", type=int, default=DEFAULT_VARIANT_COUNT,
                   help=f"A/B de N imágenes (1-{MAX_VARIANTS}, defecto {DEFAULT_VARIANT_COUNT}) con el "
                        f"workflow v2 y FluxGuidance {GUIDANCE_RANGE[0]}-{GUIDANCE_RANGE[1]} en un solo pod")
    p.add_argument("--dataset", default=None, metavar="IDS",
                   help=f"dataset (MH-295): variaciones de ariana_images.yaml, p. ej. v01-v08 (máx. "
                        f"{DATASET_BATCH_MAX} por pod); candidatas en <out>/pending/, nunca approved/. "
                        "Exige FLUX_FP8_SHA256 (o --model-sha256)")
    p.add_argument("--guidance", type=float, default=DEFAULT_GUIDANCE,
                   help=f"FluxGuidance del dataset (defecto {DEFAULT_GUIDANCE}; rango "
                        f"{GUIDANCE_RANGE[0]}-{GUIDANCE_RANGE[1]})")
    p.add_argument("--model-sha256", default=None,
                   help="sha256 del modelo fp8 (o variable FLUX_FP8_SHA256); obligatorio con --dataset --execute")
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
    items: list[DatasetItem] | None = None
    variants: list[Variant] | None = None
    try:
        if a.dataset:
            items = dataset_items(parse_dataset_ids(a.dataset))
            dataset_workflow(items[0], a.guidance)  # valida el guidance antes de cualquier cosa
        else:
            variants = default_variants(a.variants)
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    if not a.execute:
        print(json.dumps(dry_run(out, variants, items, a.guidance)))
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
    sha: str | None = None
    if items:
        try:
            sha = check_model_sha256(a.model_sha256 or env.get("FLUX_FP8_SHA256"))
        except ValueError as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 2
    key = (env.get("RUNPOD_API_KEY") or "").strip()
    if not key:
        print("RUNPOD_API_KEY vacía en el entorno: no se ejecuta (usa el simulacro).", file=sys.stderr)
        return 2
    report = execute(api_factory(key), a.image, out, cap_usd=a.cap_usd, model_revision=revision,
                     variants=variants, dataset=items, guidance=a.guidance, model_sha256=sha)
    print(json.dumps(report, default=str))
    return 0 if report["terminated"] and not report["errors"] else 1


if __name__ == "__main__":  # pragma: no cover
    import os

    sys.exit(main(sys.argv[1:], os.environ))
