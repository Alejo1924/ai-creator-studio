"""Creación de jobs: Compliance Gate -> enrutamiento -> persistencia -> cola.

Un job SOLO llega a la cola Redis si el Gate lo permite y existe un backend
válido para su clasificación (sec. 7.1 y 7.5).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import psycopg

from apps.common.db import audit
from apps.common.gate import GateFn
from apps.common.jobqueue import JobQueue

type Conn = psycopg.Connection[dict[str, Any]]

WORKFLOWS_DIR = Path(__file__).resolve().parents[2] / "workflows"
_NAME = re.compile(r"^[A-Za-z0-9_-]+$")


def read_workflow(name: str) -> dict[str, Any] | None:
    """Carga workflows/<name>.json (solo por nombre). None si no existe o es ilegible."""
    if not _NAME.match(name):
        return None
    try:
        data = json.loads((WORKFLOWS_DIR / f"{name}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def gate_check(
    conn: Conn, gate: GateFn, job: dict[str, Any], persona: dict[str, Any]
) -> tuple[bool, str | None, dict[str, Any] | None]:
    """Evalúa el Gate (que también elige backend). Devuelve (allowed, motivo, backend).

    El workflow se carga y se pasa al Gate para inspeccionar nodos prohibidos (face swap).
    Si no se puede cargar, se bloquea (fallo cerrado).
    """
    workflow = read_workflow(job["workflow_name"])
    if workflow is None:
        return False, "workflow no encontrado o ilegible", None
    backends = conn.execute("SELECT * FROM backends ORDER BY name").fetchall()
    res = gate(
        workflow=workflow,
        prompt=job["prompt"],
        negative_prompt=job.get("negative_prompt", ""),
        content_rating=job["content_rating"],
        intended_use=job.get("intended_use", "internal"),
        apparent_age_min=persona["apparent_age_min"],
        backends=backends,
    )
    backend = next((b for b in backends if str(b["id"]) == res.backend_id), None)
    if res.allowed and backend is None:
        return False, "el Gate no eligió un backend válido", None
    return res.allowed, "; ".join(res.reasons) or None, backend


_RATING_ORDER = {"sfw": 0, "adult": 1}


def check_source_asset(conn: Conn, job: dict[str, Any]) -> tuple[str | None, str | None]:
    """I2V (req. 2 y 7.6): la imagen de entrada es un asset del propio sistema leído de la BD.

    Devuelve (motivo_de_bloqueo, nombre_de_input). Sin source_asset_id -> (None, None).
    Solo vale un asset review_status='approved', de tipo imagen, y el rating del job no
    puede ser menor que el del job que lo generó. Falla cerrado.
    """
    src = job.get("source_asset_id")
    if src is None:
        return None, None
    try:
        row = conn.execute(
            "SELECT a.id, a.kind, a.review_status, j.content_rating"
            " FROM assets a JOIN jobs j ON j.id = a.job_id WHERE a.id = %s",
            (str(src),),
        ).fetchone()
    except psycopg.errors.InvalidTextRepresentation:
        conn.rollback()
        row = None
    if row is None:
        return "asset de origen no existe", None
    if row["review_status"] != "approved":
        return "asset de origen no está approved", None
    if row["kind"] != "image":
        return "asset de origen no es una imagen", None
    if _RATING_ORDER.get(job["content_rating"], -1) < _RATING_ORDER.get(row["content_rating"], 99):
        return "el rating del job es menor que el del asset de origen", None
    return None, f"{row['id']}.png"


def create_job(
    conn: Conn, queue: JobQueue, gate: GateFn, data: dict[str, Any], actor: str = "api"
) -> dict[str, Any]:
    persona = conn.execute("SELECT * FROM personas WHERE id = %s", (data["persona_id"],)).fetchone()
    if persona is None:
        raise LookupError("persona no existe")

    allowed, reason, backend = gate_check(conn, gate, data, persona)
    src_reason, _ = check_source_asset(conn, data)
    if src_reason:
        allowed, reason = False, src_reason
    requested_src = str(data["source_asset_id"]) if data.get("source_asset_id") else None
    # Si el origen es inválido el job queda blocked sin FK (el id pedido va al audit_log).
    data = {**data, "source_asset_id": None if src_reason else requested_src}

    status = "queued" if allowed else "blocked"
    row = conn.execute(
        "INSERT INTO jobs (persona_id, type, content_rating, intended_use, prompt, negative_prompt,"
        " seed, workflow_name, model, lora, priority, backend_id, status, error,"
        " source_asset_id)"
        " VALUES (%(persona_id)s, %(type)s, %(content_rating)s, %(intended_use)s, %(prompt)s,"
        " %(negative_prompt)s, %(seed)s, %(workflow_name)s, %(model)s, %(lora)s, %(priority)s,"
        " %(backend_id)s, %(status)s, %(error)s, %(source_asset_id)s) RETURNING *",
        {
            **data,
            "lora": persona["lora_path"],
            "backend_id": backend["id"] if backend else None,
            "status": status,
            "error": None if allowed else reason,
        },
    ).fetchone()
    assert row is not None
    audit(
        conn, "job", row["id"], "job.created" if allowed else "job.blocked", actor,
        {"reason": reason, "backend": backend["name"] if backend else None,
         "content_rating": data["content_rating"], "seed": data["seed"],
         "workflow_name": data["workflow_name"], "source_asset_id": requested_src},
    )
    conn.commit()
    if allowed:  # encolar solo después de confirmar la fila
        queue.enqueue(str(row["id"]), data["priority"])
    return row
