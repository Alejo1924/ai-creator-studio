"""Procesa un job de la cola: re-verifica cumplimiento, ejecuta ComfyUI, guarda assets pending."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from apps.common.db import audit
from apps.common.gate import GateFn
from apps.common.jobqueue import JobQueue
from apps.common.notifier import Notifier, PendingAsset
from apps.common.ports import ComfyClient, Storage, Watermarker
from apps.common.service import Conn, gate_check

log = logging.getLogger("worker")


def _block(conn: Conn, job_id: str, reason: str) -> str:
    conn.execute("UPDATE jobs SET status='blocked', error=%s WHERE id=%s", (reason, job_id))
    audit(conn, "job", job_id, "job.blocked", "worker", {"reason": reason})
    conn.commit()
    return "blocked"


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
    comfy: ComfyClient,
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

    conn.execute("UPDATE jobs SET status='running', error=NULL WHERE id=%s", (job_id,))
    audit(conn, "job", job_id, "job.dispatched", "worker", {"backend": backend["name"]})
    conn.commit()

    try:
        outputs = comfy.run(
            backend["endpoint"],
            job["workflow_name"],
            {
                "trigger": persona["lora_trigger"],
                "lora": job["lora"],
                "prompt": job["prompt"],
                "negative_prompt": job["negative_prompt"],
                "seed": job["seed"],
                "model": job["model"],
            },
        )
        if not outputs:
            raise RuntimeError("ComfyUI no devolvió resultados")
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
        conn.execute("UPDATE jobs SET status='done', error=NULL WHERE id=%s", (job_id,))
        audit(conn, "job", job_id, "job_done", "worker", {"assets": len(staged)})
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
