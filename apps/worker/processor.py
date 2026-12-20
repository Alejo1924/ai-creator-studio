"""Procesa un job de la cola: re-verifica cumplimiento, ejecuta ComfyUI, guarda assets pending."""

from __future__ import annotations

import logging
import math
import os
import uuid
from collections.abc import Callable
from typing import Any

from apps.common.db import audit
from apps.common.gate import GateFn
from apps.common.jobqueue import JobQueue
from apps.common.notifier import Notifier, PendingAsset
from apps.common.ports import ComfyClient, Storage, Watermarker
from apps.common.service import Conn, check_source_asset, gate_check
from core.comfy.workflows import approved_inputs

log = logging.getLogger("worker")


def _block(conn: Conn, job_id: str, reason: str) -> str:
    conn.execute("UPDATE jobs SET status='blocked', error=%s WHERE id=%s", (reason, job_id))
    audit(conn, "job", job_id, "job.blocked", "worker", {"reason": reason})
    conn.commit()
    return "blocked"


def _valid_cost(value: float | None, job_id: str) -> float | None:
    """Costo por job (hito 9): solo valores finitos y >= 0; si no, se descarta con aviso."""
    if value is None:
        return None
    if not math.isfinite(value) or value < 0:
        log.warning("costo inválido ignorado para job %s", job_id)
        return None
    return round(value, 6)


DEFAULT_MAX_COST_PER_DAY_USD = 5.0


def _daily_cap(env: Any = None) -> float:
    """RUNPOD_MAX_COST_PER_DAY_USD; si falta o es inválida, el valor por defecto (falla cerrado)."""
    raw = (os.environ if env is None else env).get("RUNPOD_MAX_COST_PER_DAY_USD", "")
    try:
        cap = float(raw)
    except ValueError:
        return DEFAULT_MAX_COST_PER_DAY_USD
    return cap if math.isfinite(cap) and cap >= 0 else DEFAULT_MAX_COST_PER_DAY_USD


DEFAULT_MAX_COST_PER_JOB_USD = 3.0  # los topes no son secretos: viven en el código


def is_runpod(backend: dict[str, Any]) -> bool:
    """Mismo criterio que MH-118: 'runpod' en type, name o endpoint (sin distinguir mayúsculas)."""
    return any("runpod" in str(backend.get(k, "")).casefold() for k in ("type", "name", "endpoint"))


def _job_cap(env: Any = None) -> float:
    """RUNPOD_MAX_COST_PER_JOB_USD; si falta o es inválida, el valor por defecto (falla cerrado).
    Un valor válido del entorno cambia el tope de forma explícita."""
    raw = (os.environ if env is None else env).get("RUNPOD_MAX_COST_PER_JOB_USD", "")
    try:
        cap = float(raw)
    except ValueError:
        return DEFAULT_MAX_COST_PER_JOB_USD
    return cap if math.isfinite(cap) and cap >= 0 else DEFAULT_MAX_COST_PER_JOB_USD


def _estimate_per_job() -> float:
    """Costo conservador de un job RunPod sin costo registrado: el máximo permitido por job
    (nunca 0, aunque el tope valga 0)."""
    return _job_cap() or DEFAULT_MAX_COST_PER_JOB_USD


def _daily_cap_reason(conn: Conn, backend: dict[str, Any]) -> str | None:
    """Tope diario de gasto en backends RunPod (día UTC). None si se puede despachar.

    Cuentan los jobs ya despachados (running/done/failed, o en cola tras un intento fallido).
    Si no tienen cost_usd (fallo, timeout, costo no informado), suman la estimación
    conservadora: el gasto que no se puede medir no se trata como 0.
    """
    if not is_runpod(backend):
        return None
    try:
        spent = _spent_today(conn)
    except Exception as exc:  # noqa: BLE001 - gasto desconocido => se bloquea (falla cerrado)
        conn.rollback()
        log.warning("no se pudo leer el gasto del día (%s)", type(exc).__name__)
        return "gasto diario de RunPod desconocido: job bloqueado por seguridad"
    cap = _daily_cap()
    if spent >= cap:
        return f"tope diario de costo RunPod alcanzado ({spent:.2f} >= {cap:.2f} USD)"
    return None


def _spent_today(conn: Conn) -> float:
    row = conn.execute(
        "SELECT COALESCE(SUM(COALESCE(j.cost_usd, %s)), 0) AS spent FROM jobs j"
        " JOIN backends b ON b.id = j.backend_id"
        " WHERE (b.type ILIKE '%%runpod%%' OR b.name ILIKE '%%runpod%%'"
        "        OR b.endpoint ILIKE '%%runpod%%')"
        " AND (j.created_at AT TIME ZONE 'UTC')::date = (now() AT TIME ZONE 'UTC')::date"
        " AND (j.status IN ('running', 'done', 'failed') OR (j.status = 'queued' AND EXISTS ("
        "      SELECT 1 FROM audit_log a WHERE a.entity = 'job' AND a.entity_id = j.id::text"
        "      AND a.action IN ('job_retry', 'job.dispatched'))))",
        (_estimate_per_job(),),
    ).fetchone()
    if row is None:
        raise RuntimeError("sin resultado")
    return float(row["spent"])


def _notify(
    notifier: Notifier | None, rating: str, staged: list[tuple[uuid.UUID, str, Any]], total: int
) -> None:
    if notifier is None:
        return
    try:  # un aviso fallido jamás afecta al job
        notifier.notify_pending(
            [PendingAsset(str(a), o.kind, rating) for a, _, o in staged], total
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("notifier falló (%s)", type(exc).__name__)


def process_job(
    conn: Conn,
    queue: JobQueue,
    job_id: str,
    comfy: ComfyClient | Callable[[dict[str, Any]], ComfyClient],
    watermarker: Watermarker,
    storage: Storage,
    gate: GateFn,
    notifier: Notifier | None = None,
) -> str:
    job = conn.execute("SELECT * FROM jobs WHERE id=%s FOR UPDATE", (job_id,)).fetchone()
    if job is None or job["status"] != "queued":
        conn.rollback()
        return "skipped"
    persona = conn.execute("SELECT * FROM personas WHERE id=%s", (job["persona_id"],)).fetchone()
    backend = (
        conn.execute("SELECT * FROM backends WHERE id=%s", (job["backend_id"],)).fetchone()
        if job["backend_id"] else None
    )
    assert persona is not None

    # Defensa en profundidad: se vuelve a validar justo antes de gastar GPU.
    allowed, reason, _ = gate_check(conn, gate, job, persona)
    if not allowed:
        return _block(conn, job_id, reason or "bloqueado por el Compliance Gate")
    if backend is None or not backend["active"]:
        return _block(conn, job_id, "backend no disponible")
    if job["content_rating"] == "adult" and not backend["adult_allowed"]:
        return _block(conn, job_id, "job adult en backend sin adult_allowed")

    cap_reason = _daily_cap_reason(conn, backend)
    if cap_reason:
        return _block(conn, job_id, cap_reason)

    # I2V: el origen sale de la BD (no del body) y debe ser un asset approved con rating <= job.
    src_reason, input_name = check_source_asset(conn, job)
    if src_reason:
        return _block(conn, job_id, src_reason)

    conn.execute("UPDATE jobs SET status='running', error=NULL WHERE id=%s", (job_id,))
    audit(conn, "job", job_id, "job.dispatched", "worker", {"backend": backend["name"]})
    conn.commit()

    try:
        client = comfy(backend) if callable(comfy) else comfy  # adaptador por tipo de backend
        params = {
            "trigger": persona["lora_trigger"],
            "lora": job["lora"],
            "prompt": job["prompt"],
            "negative_prompt": job["negative_prompt"],
            "seed": job["seed"],
            "model": job["model"],
        }
        if input_name is None:
            result = client.run(backend["endpoint"], job["workflow_name"], params)
        else:  # solo este asset approved es válido como LoadImage mientras dura la ejecución
            params["input_image"] = input_name
            with approved_inputs([input_name]):
                result = client.run(backend["endpoint"], job["workflow_name"], params)
        outputs = result.outputs
        if not outputs:
            raise RuntimeError("ComfyUI no devolvió resultados")
        cost = _valid_cost(result.cost_usd, job_id)
        job_cap = _job_cap()
        if is_runpod(backend) and cost is not None and cost > job_cap:
            # Tope por job: se descarta el resultado (no se guardan assets), se registra el
            # gasto real para el tope diario y no se reintenta.
            msg = f"costo del job {cost:.4f} USD supera el tope por job ({job_cap:.2f} USD)"
            conn.execute(
                "UPDATE jobs SET status='failed', error=%s, cost_usd=%s WHERE id=%s",
                (msg, cost, job_id),
            )
            audit(conn, "job", job_id, "job.cost_exceeded", "worker",
                  {"cost_usd": cost, "cap_usd": job_cap, "backend": backend["name"]})
            conn.commit()
            queue.done(job_id)
            return "failed"
        staged: list[tuple[uuid.UUID, str, Any]] = []
        for i, out in enumerate(outputs):
            # Sec. 7.3: no se confía en el flag del workflow; se verifica la marca real y,
            # si falta, se aplica el respaldo ffmpeg. El flag final es lo verificado.
            if not (out.watermark_applied and watermarker.has_watermark(out)):
                out = watermarker.apply(out)
            out.watermark_applied = bool(watermarker.has_watermark(out))
            ext = "mp4" if out.kind == "video" else "png"
            asset_id = uuid.uuid4()
            key = f"pending/{job_id}/{asset_id}.{ext}"
            storage.put(key, out.data, "video/mp4" if ext == "mp4" else "image/png")
            staged.append((asset_id, key, out))
        for asset_id, key, out in staged:
            conn.execute(
                "INSERT INTO assets (id, job_id, r2_key, kind, width, height, duration_s,"
                " watermark_applied) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (asset_id, job_id, key, out.kind, out.width, out.height, out.duration_s,
                 out.watermark_applied),
            )
        conn.execute(
            "UPDATE jobs SET status='done', error=NULL, cost_usd=%s WHERE id=%s", (cost, job_id)
        )
        audit(conn, "job", job_id, "job.done", "worker",
              {"assets": len(staged), "cost_usd": cost, "backend": backend["name"],
               "backend_type": backend["type"]})
        total = conn.execute(
            "SELECT count(*) AS n FROM assets WHERE review_status='pending'"
        ).fetchone()
        conn.commit()
        queue.done(job_id)
        _notify(notifier, job["content_rating"], staged, int(total["n"]) if total else 0)
        return "done"
    except Exception as exc:  # noqa: BLE001 - cualquier fallo se reintenta o se marca failed
        conn.rollback()
        retry = queue.fail(job_id, job["priority"])
        status = "queued" if retry else "failed"
        conn.execute("UPDATE jobs SET status=%s, error=%s WHERE id=%s", (status, str(exc), job_id))
        audit(conn, "job", job_id, "job_retry" if retry else "job_failed", "worker",
              {"error": str(exc), "attempts": queue.attempts(job_id)})
        conn.commit()
        return "retry" if retry else "failed"
