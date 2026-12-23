"""Registro en audit_log del sha256 observado del modelo (modo TOFU de start.sh) y de la decisión del dueño.

Flujo: start.sh (FLUX_FP8_TOFU=1) escribe `<modelo>.tofu` con estado «unverified». En el servidor:

    python -m apps.common.model_pin observe /ruta/flux1-dev-fp8.safetensors.tofu
    python -m apps.common.model_pin confirm <sha256> --actor dueno --note "coincide con Hugging Face"
    python -m apps.common.model_pin reject  <sha256> --actor dueno --note "no coincide"

audit_log es de solo inserción: cada paso es una fila nueva. Confirmar NO crea `.verified` ni cambia nada
en el modelo: el dueño debe además fijar FLUX_FP8_SHA256. Sin una confirmación registrada,
`is_model_confirmed` devuelve False y el checkpoint no debe usarse para dataset, entrenamiento ni assets reales.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import psycopg

from apps.common.db import audit, connect

__all__ = [
    "ModelNotConfirmed", "ModelPinError", "is_model_confirmed", "latest_status", "read_tofu",
    "record_decision", "record_observed", "require_model_confirmed",
]

ENTITY = "model_checkpoint"
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
DECISIONS = {"confirm": "confirmed", "reject": "rejected"}


class ModelPinError(ValueError):
    pass


def _sha(value: str) -> str:
    sha = value.strip().lower()
    if not SHA_RE.match(sha):
        raise ModelPinError("sha256 no válido (64 caracteres hexadecimales)")
    return sha


def read_tofu(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text())
    data["sha256"] = _sha(str(data.get("sha256", "")))
    if data.get("status") != "unverified":
        raise ModelPinError("el archivo .tofu debe tener status=unverified")
    return data


def record_observed(
    conn: psycopg.Connection[dict[str, Any]], tofu_file: Path, actor: str = "server"
) -> str:
    """Registra el hash observado con estado «unverified». Devuelve el sha256."""
    data = read_tofu(tofu_file)
    audit(conn, ENTITY, data["sha256"], "model.hash_observed", actor,
          {"status": "unverified", "file": data.get("file"), "size": data.get("size"),
           "mtime": data.get("mtime")})
    return str(data["sha256"])


def latest_status(conn: psycopg.Connection[dict[str, Any]], sha256: str) -> str | None:
    """«unverified», «confirmed», «rejected» o None si nunca se observó."""
    row = conn.execute(
        "SELECT action, payload_json FROM audit_log WHERE entity = %s AND entity_id = %s"
        " ORDER BY id DESC LIMIT 1",
        (ENTITY, _sha(sha256)),
    ).fetchone()
    if row is None:
        return None
    status = row["payload_json"].get("status")
    return str(status) if status else None


def record_decision(
    conn: psycopg.Connection[dict[str, Any]], sha256: str, decision: str, actor: str, note: str = ""
) -> None:
    """Confirmación o rechazo del dueño; exige que el hash se haya observado antes."""
    if decision not in DECISIONS.values():
        raise ModelPinError("decisión no válida (confirmed|rejected)")
    if not actor.strip() or actor.strip() in {"server", "worker"}:
        raise ModelPinError("la decisión la toma una persona: indica --actor con su nombre")
    sha = _sha(sha256)
    if latest_status(conn, sha) is None:
        raise ModelPinError("ese sha256 no fue observado: ejecuta primero «observe»")
    observers = {
        r["actor"] for r in conn.execute(
            "SELECT DISTINCT actor FROM audit_log WHERE entity = %s AND entity_id = %s AND action = %s",
            (ENTITY, sha, "model.hash_observed"),
        ).fetchall()
    }
    if actor.strip() in observers:
        raise ModelPinError("quien confirma o rechaza no puede ser quien registró la observación "
                            f"({actor.strip()}): usa el nombre del dueño/revisor, distinto del observador")
    audit(conn, ENTITY, sha, f"model.hash_{decision}", actor.strip(),
          {"status": decision, "note": note})


def is_model_confirmed(conn: psycopg.Connection[dict[str, Any]], sha256: str) -> bool:
    return latest_status(conn, sha256) == "confirmed"


class ModelNotConfirmed(ModelPinError):
    """El checkpoint no tiene una confirmación del dueño en audit_log."""


def require_model_confirmed(conn: psycopg.Connection[dict[str, Any]], sha256: str) -> None:
    """Guarda para dataset, entrenamiento y assets reales: lanza si el hash no está «confirmed».

    Los caminos que usen el checkpoint para esos fines DEBEN llamarla antes. La salida del Paso 1
    (hash «unverified») es solo prueba técnica y no pasa esta guarda.
    """
    status = latest_status(conn, sha256)
    if status != "confirmed":
        raise ModelNotConfirmed(
            f"checkpoint no confirmado por el dueño (estado: {status or 'nunca observado'}): "
            "no se usa para dataset, entrenamiento ni assets reales"
        )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m apps.common.model_pin")
    sub = p.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("observe")
    o.add_argument("tofu_file", type=Path)
    for name in DECISIONS:
        d = sub.add_parser(name)
        d.add_argument("sha256")
        d.add_argument("--actor", required=True)
        d.add_argument("--note", default="")
    a = p.parse_args(argv)
    try:
        conn = connect()
        with conn:
            if a.cmd == "observe":
                print("registrado (unverified):", record_observed(conn, a.tofu_file))
            else:
                record_decision(conn, a.sha256, DECISIONS[a.cmd], a.actor, a.note)
                print("registrado:", DECISIONS[a.cmd])
    except (ModelPinError, OSError, json.JSONDecodeError) as e:
        print("ERROR:", e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
