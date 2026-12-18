"""Creación de jobs: Compliance Gate -> enrutamiento -> persistencia -> cola.

Un job SOLO llega a la cola Redis si el Gate lo permite y existe un backend
válido para su clasificación (sec. 7.1 y 7.5).
"""

from __future__ import annotations

from typing import Any

import psycopg

from apps.common.db import audit
from apps.common.gate import GateFn
from apps.common.jobqueue import JobQueue

Conn = psycopg.Connection[dict[str, Any]]


def gate_check(
    conn: Conn, gate: GateFn, job: dict[str, Any], persona: dict[str, Any]
) -> tuple[bool, str | None, dict[str, Any] | None]:
    """Evalúa el Gate (que también elige backend). Devuelve (allowed, motivo, backend)."""
    backends = conn.execute("SELECT * FROM backends ORDER BY name").fetchall()
    res = gate(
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


def create_job(
    conn: Conn, queue: JobQueue, gate: GateFn, data: dict[str, Any], actor: str = "api"
) -> dict[str, Any]:
    persona = conn.execute("SELECT * FROM personas WHERE id = %s", (data["persona_id"],)).fetchone()
    if persona is None:
        raise LookupError("persona no existe")

    allowed, reason, backend = gate_check(conn, gate, data, persona)

    status = "queued" if allowed else "blocked"
    row = conn.execute(
        "INSERT INTO jobs (persona_id, type, content_rating, intended_use, prompt, negative_prompt,"
        " seed, workflow_name, model, lora, priority, backend_id, status, error)"
        " VALUES (%(persona_id)s, %(type)s, %(content_rating)s, %(intended_use)s, %(prompt)s,"
        " %(negative_prompt)s, %(seed)s, %(workflow_name)s, %(model)s, %(lora)s, %(priority)s,"
        " %(backend_id)s, %(status)s, %(error)s) RETURNING *",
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
         "workflow_name": data["workflow_name"]},
    )
    conn.commit()
    if allowed:  # encolar solo después de confirmar la fila
        queue.enqueue(str(row["id"]), data["priority"])
    return row
