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


def select_backend(conn: Conn, content_rating: str) -> dict[str, Any] | None:
    if content_rating == "adult":
        sql = "SELECT * FROM backends WHERE active AND adult_allowed ORDER BY name LIMIT 1"
    else:
        sql = "SELECT * FROM backends WHERE active ORDER BY adult_allowed, name LIMIT 1"
    return conn.execute(sql).fetchone()  # type: ignore[arg-type]


def gate_check(gate: GateFn, job: dict[str, Any], persona: dict[str, Any]) -> tuple[bool, str | None]:
    res = gate(
        prompt=job["prompt"],
        negative_prompt=job.get("negative_prompt", ""),
        content_rating=job["content_rating"],
        intended_use=job.get("intended_use", "internal"),
        apparent_age_min=persona["apparent_age_min"],
    )
    return res.allowed, res.reason


def create_job(
    conn: Conn, queue: JobQueue, gate: GateFn, data: dict[str, Any], actor: str = "api"
) -> dict[str, Any]:
    persona = conn.execute("SELECT * FROM personas WHERE id = %s", (data["persona_id"],)).fetchone()
    if persona is None:
        raise LookupError("persona no existe")

    allowed, reason = gate_check(gate, data, persona)
    backend = None
    if allowed:
        backend = select_backend(conn, data["content_rating"])
        if backend is None:
            allowed, reason = False, "sin backend activo autorizado para esta clasificación"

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
        conn, "job", row["id"], "job_queued" if allowed else "job_blocked", actor,
        {"reason": reason, "backend": backend["name"] if backend else None,
         "content_rating": data["content_rating"], "seed": data["seed"],
         "workflow_name": data["workflow_name"]},
    )
    conn.commit()
    if allowed:  # encolar solo después de confirmar la fila
        queue.enqueue(str(row["id"]), data["priority"])
    return row
