"""Scheduler: dispara lotes de generación. TODO job pasa por apps.common.service.create_job,
es decir, por el Compliance Gate antes de encolarse (sec. 7). No inserta jobs por su cuenta.
Los lotes son SFW e internos; nada se publica sin revisión humana en el panel (7.4)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from apps.common.db import audit
from apps.common.gate import GateFn
from apps.common.jobqueue import JobQueue
from apps.common.service import Conn, create_job
from core.prompts import PromptError, build_prompt

MAX_BATCH = 50


@dataclass
class BatchResult:
    created: list[str] = field(default_factory=list)
    blocked: list[str] = field(default_factory=list)
    skipped: bool = False  # el lote con esta `key` ya se había ejecutado


def run_batch(
    conn: Conn,
    queue: JobQueue,
    gate: GateFn,
    *,
    persona_id: str,
    template: str,
    count: int,
    base_seed: int,
    workflow_name: str,
    job_type: str = "image",
    model: str | None = None,
    key: str | None = None,
) -> BatchResult:
    if not 1 <= count <= MAX_BATCH:
        raise ValueError(f"count debe estar entre 1 y {MAX_BATCH}")
    persona = conn.execute("SELECT * FROM personas WHERE id=%s", (persona_id,)).fetchone()
    if persona is None:
        raise LookupError("persona no existe")
    if key and conn.execute(
        "SELECT 1 FROM audit_log WHERE entity='batch' AND action='batch.run'"
        " AND payload_json->>'key'=%s",
        (key,),
    ).fetchone():
        return BatchResult(skipped=True)

    result = BatchResult()
    for i in range(count):
        seed = base_seed + i
        built = build_prompt(template, persona["lora_trigger"], seed)
        data: dict[str, Any] = {
            "persona_id": persona_id, "type": job_type, "content_rating": "sfw",
            "intended_use": "internal", "prompt": built.prompt,
            "negative_prompt": built.negative_prompt, "seed": seed,
            "workflow_name": workflow_name, "model": model, "priority": 5,
        }
        row = create_job(conn, queue, gate, data, actor="scheduler")
        (result.created if row["status"] == "queued" else result.blocked).append(str(row["id"]))
    audit(conn, "batch", persona_id, "batch.run", "scheduler",
          {"key": key, "template": template, "created": len(result.created),
           "blocked": len(result.blocked)})
    conn.commit()
    return result


__all__ = ["BatchResult", "PromptError", "run_batch"]
