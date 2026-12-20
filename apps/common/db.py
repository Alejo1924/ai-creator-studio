from __future__ import annotations

import json
import os
from typing import Any

import psycopg
from psycopg.rows import dict_row


def database_url() -> str:
    url = os.environ.get("POSTGRES_URL") or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("Falta POSTGRES_URL (o DATABASE_URL)")
    return url


def connect(url: str | None = None) -> psycopg.Connection[dict[str, Any]]:
    return psycopg.connect(url or database_url(), row_factory=dict_row)


def audit(
    conn: psycopg.Connection[dict[str, Any]],
    entity: str,
    entity_id: Any,
    action: str,
    actor: str,
    payload: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        "INSERT INTO audit_log (entity, entity_id, action, actor, payload_json)"
        " VALUES (%s, %s, %s, %s, %s::jsonb)",
        (entity, str(entity_id), action, actor, json.dumps(payload or {}, default=str)),
    )
