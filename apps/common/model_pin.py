"""Registro del sha256 observado del modelo (modo TOFU de start.sh) y de la decisión del dueño.

Flujo: start.sh (FLUX_FP8_TOFU=1) escribe `<modelo>.tofu` con estado «unverified». En el servidor:

    python -m apps.common.model_pin observe /ruta/flux1-dev-fp8.safetensors.tofu --actor coulson
    python -m apps.common.model_pin confirm <sha256> --actor dueno --note "coincide con Hugging Face"
    python -m apps.common.model_pin reject  <sha256> --actor dueno --note "no coincide"

Mientras no exista la BD del Studio, el mismo flujo corre contra un JSONL de solo anexar
(`--backend jsonl` o MODEL_PIN_BACKEND=jsonl; ruta ABSOLUTA en MODEL_PIN_AUDIT_JSONL). Cada línea
encadena el sha256 de la anterior (`prev`): editar o borrar una línea intermedia rompe la cadena y
todas las lecturas fallan cerradas (no confirmado). Cuando exista audit_log:

    python -m apps.common.model_pin import-jsonl     # idempotente (hash + acción + fecha)

audit_log es de solo inserción: cada paso es una fila nueva. Confirmar NO crea `.verified` ni cambia nada
en el modelo: el dueño debe además fijar FLUX_FP8_SHA256. Sin una confirmación registrada,
`is_model_confirmed` devuelve False y el checkpoint no debe usarse para dataset, entrenamiento ni assets reales.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg

from apps.common.db import audit, connect

__all__ = [
    "JsonlStore", "ModelNotConfirmed", "ModelPinError", "import_jsonl_to_audit_log",
    "is_model_confirmed", "latest_status", "read_tofu", "record_decision", "record_observed",
    "require_model_confirmed",
]

Conn = psycopg.Connection[dict[str, Any]]
ENTITY = "model_checkpoint"
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
DECISIONS = {"confirm": "confirmed", "reject": "rejected"}
JSONL_ENV = "MODEL_PIN_AUDIT_JSONL"
GENESIS = "0" * 64
ACTIONS = {"model.hash_observed": "unverified", "model.hash_confirmed": "confirmed",
           "model.hash_rejected": "rejected"}
NON_HUMAN = {"server", "worker"}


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


def _observed_payload(data: dict[str, Any]) -> dict[str, Any]:
    return {"status": "unverified", "file": data.get("file"), "size": data.get("size"),
            "mtime": data.get("mtime")}


# ------------------------------------------------------------------ backend BD (audit_log)

def _db_observed(conn: Conn, tofu_file: Path, actor: str) -> str:
    data = read_tofu(tofu_file)
    audit(conn, ENTITY, data["sha256"], "model.hash_observed", actor, _observed_payload(data))
    return str(data["sha256"])


def _db_status(conn: Conn, sha256: str) -> str | None:
    row = conn.execute(
        "SELECT action, payload_json FROM audit_log WHERE entity = %s AND entity_id = %s"
        " ORDER BY id DESC LIMIT 1",
        (ENTITY, _sha(sha256)),
    ).fetchone()
    if row is None:
        return None
    status = row["payload_json"].get("status")
    return str(status) if status else None


def _db_decision(conn: Conn, sha256: str, decision: str, actor: str, note: str) -> None:
    if not actor.strip() or actor.strip() in NON_HUMAN:
        raise ModelPinError("la decisión la toma una persona: indica --actor con su nombre")
    sha = _sha(sha256)
    if _db_status(conn, sha) is None:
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


# ------------------------------------------------------------------ backend JSONL (solo anexar)

@dataclass(frozen=True)
class JsonlStore:
    """Registro JSONL de solo anexar. La ruta debe ser absoluta y no ser un symlink."""

    path: Path

    def __post_init__(self) -> None:
        if not self.path.is_absolute():
            raise ModelPinError(f"la ruta del JSONL debe ser absoluta: {self.path}")
        if self.path.is_symlink():
            raise ModelPinError("la ruta del JSONL no puede ser un symlink")

    @classmethod
    def from_env(cls, env: Any = None) -> JsonlStore:
        raw = str((os.environ if env is None else env).get(JSONL_ENV, "")).strip()
        if not raw:
            raise ModelPinError(f"falta {JSONL_ENV} (ruta absoluta del JSONL de auditoría)")
        return cls(Path(raw))


def _line_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _parse(content: str, where: str) -> list[dict[str, Any]]:
    """Lee y valida la cadena de hashes; cualquier línea mala lanza (falla cerrado)."""
    records: list[dict[str, Any]] = []
    prev = GENESIS
    if content == "":
        return records
    if not content.endswith("\n"):
        raise ModelPinError(f"{where}: última línea sin salto de línea (archivo truncado)")
    for n, raw in enumerate(content[:-1].split("\n"), 1):
        try:
            rec = json.loads(raw)
        except json.JSONDecodeError as e:
            raise ModelPinError(f"{where}: línea {n} no es JSON válido") from e
        if not isinstance(rec, dict) or rec.get("prev") != prev:
            raise ModelPinError(f"{where}: línea {n} rompe la cadena de hashes (archivo alterado)")
        records.append(rec)
        prev = _line_hash(raw)
    return records


def _replay(records: list[dict[str, Any]], where: str = "JSONL") -> dict[str, str]:
    """Aplica las mismas reglas que la versión con BD; devuelve sha -> último estado."""
    status: dict[str, str] = {}
    observers: dict[str, set[str]] = {}
    for n, rec in enumerate(records, 1):
        action, actor = str(rec.get("action")), str(rec.get("actor", "")).strip()
        if rec.get("entity") != ENTITY or action not in ACTIONS or not isinstance(rec.get("ts"), str):
            raise ModelPinError(f"{where}: línea {n} con campos no válidos")
        sha = _sha(str(rec.get("entity_id", "")))
        payload = rec.get("payload")
        if not isinstance(payload, dict) or payload.get("status") != ACTIONS[action]:
            raise ModelPinError(f"{where}: línea {n} con estado incoherente")
        if action == "model.hash_observed":
            observers.setdefault(sha, set()).add(actor)
        else:
            if not actor or actor in NON_HUMAN:
                raise ModelPinError("la decisión la toma una persona: indica --actor con su nombre")
            if sha not in status:
                raise ModelPinError("ese sha256 no fue observado: ejecuta primero «observe»")
            if actor in observers[sha]:
                raise ModelPinError("quien confirma o rechaza no puede ser quien registró la observación "
                                    f"({actor}): usa el nombre del dueño/revisor, distinto del observador")
        status[sha] = ACTIONS[action]
    return status


def _load(store: JsonlStore) -> list[dict[str, Any]]:
    try:
        content = store.path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError) as e:
        raise ModelPinError(f"no se pudo leer el JSONL: {e}") from e
    records = _parse(content, str(store.path))
    _replay(records, str(store.path))
    return records


def _jsonl_append(store: JsonlStore, action: str, sha: str, actor: str, payload: dict[str, Any]) -> None:
    """Valida el archivo completo + la línea nueva bajo bloqueo exclusivo y solo entonces anexa."""
    try:
        fd = os.open(store.path, os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    except OSError as e:
        raise ModelPinError(f"no se pudo abrir el JSONL: {e}") from e
    with os.fdopen(fd, "r+b") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        fh.seek(0)
        try:
            content = fh.read().decode("utf-8")
        except UnicodeDecodeError as e:
            raise ModelPinError("el JSONL no es UTF-8 válido") from e
        records = _parse(content, str(store.path))
        prev = _line_hash(content[:-1].rsplit("\n", 1)[-1]) if records else GENESIS
        rec = {"ts": datetime.now(UTC).isoformat(), "entity": ENTITY, "entity_id": sha,
               "action": action, "actor": actor, "payload": payload, "prev": prev}
        line = json.dumps(rec, sort_keys=True, ensure_ascii=False, default=str)
        _replay([*records, json.loads(line)], str(store.path))
        fh.write((line + "\n").encode("utf-8"))
        fh.flush()
        os.fsync(fh.fileno())


def import_jsonl_to_audit_log(conn: Conn, store: JsonlStore) -> dict[str, int]:
    """Vuelca el JSONL a audit_log, en orden. Idempotente por hash + acción + fecha (ts).

    Valida TODO el archivo antes de insertar (si algo falla no se inserta nada).
    """
    imported = skipped = 0
    for rec in _load(store):
        sha, action, ts = str(rec["entity_id"]), str(rec["action"]), str(rec["ts"])
        found = conn.execute(
            "SELECT 1 FROM audit_log WHERE entity = %s AND entity_id = %s AND action = %s"
            " AND payload_json->>'jsonl_ts' = %s LIMIT 1",
            (ENTITY, sha, action, ts),
        ).fetchone()
        if found:
            skipped += 1
            continue
        audit(conn, ENTITY, sha, action, str(rec["actor"]),
              {**rec["payload"], "jsonl_ts": ts, "source": "jsonl"})
        imported += 1
    return {"imported": imported, "skipped": skipped}


# ------------------------------------------------------------------ API pública (BD o JSONL)

def record_observed(src: Conn | JsonlStore, tofu_file: Path, actor: str = "server") -> str:
    """Registra el hash observado con estado «unverified». Devuelve el sha256.

    `actor` es quien observó de verdad (p. ej. «coulson»); no puede estar vacío. Esa persona
    luego no puede confirmar ni rechazar ese hash.
    """
    actor = actor.strip()
    if not actor:
        raise ModelPinError("indica quién observa (--actor): el nombre no puede estar vacío")
    if isinstance(src, JsonlStore):
        data = read_tofu(tofu_file)
        _jsonl_append(src, "model.hash_observed", data["sha256"], actor, _observed_payload(data))
        return str(data["sha256"])
    return _db_observed(src, tofu_file, actor)


def latest_status(src: Conn | JsonlStore, sha256: str) -> str | None:
    """«unverified», «confirmed», «rejected» o None si nunca se observó."""
    if isinstance(src, JsonlStore):
        return _replay(_load(src), str(src.path)).get(_sha(sha256))
    return _db_status(src, sha256)


def record_decision(
    src: Conn | JsonlStore, sha256: str, decision: str, actor: str, note: str = ""
) -> None:
    """Confirmación o rechazo del dueño; exige que el hash se haya observado antes."""
    if decision not in DECISIONS.values():
        raise ModelPinError("decisión no válida (confirmed|rejected)")
    if isinstance(src, JsonlStore):
        _jsonl_append(src, f"model.hash_{decision}", _sha(sha256), actor.strip(),
                      {"status": decision, "note": note})
        return
    _db_decision(src, sha256, decision, actor, note)


def is_model_confirmed(src: Conn | JsonlStore, sha256: str) -> bool:
    """False ante cualquier duda: JSONL ilegible, alterado o sin confirmación."""
    try:
        return latest_status(src, sha256) == "confirmed"
    except ModelPinError:
        return False


class ModelNotConfirmed(ModelPinError):
    """El checkpoint no tiene una confirmación del dueño en audit_log (o en el JSONL)."""


def require_model_confirmed(src: Conn | JsonlStore, sha256: str) -> None:
    """Guarda para dataset, entrenamiento y assets reales: lanza si el hash no está «confirmed».

    Los caminos que usen el checkpoint para esos fines DEBEN llamarla antes. La salida del Paso 1
    (hash «unverified») es solo prueba técnica y no pasa esta guarda. Con JSONL alterado lanza
    ModelPinError (también no pasa).
    """
    status = latest_status(src, sha256)
    if status != "confirmed":
        raise ModelNotConfirmed(
            f"checkpoint no confirmado por el dueño (estado: {status or 'nunca observado'}): "
            "no se usa para dataset, entrenamiento ni assets reales"
        )


def _run(src: Conn | JsonlStore, a: argparse.Namespace) -> None:
    if a.cmd == "observe":
        print("registrado (unverified):", record_observed(src, a.tofu_file, a.actor))
    else:
        record_decision(src, a.sha256, DECISIONS[a.cmd], a.actor, a.note)
        print("registrado:", DECISIONS[a.cmd])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m apps.common.model_pin")
    p.add_argument("--backend", default=os.environ.get("MODEL_PIN_BACKEND", "db"),
                   help="db (audit_log) o jsonl (MODEL_PIN_AUDIT_JSONL); por defecto MODEL_PIN_BACKEND o db")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("import-jsonl")
    o = sub.add_parser("observe")
    o.add_argument("tofu_file", type=Path)
    o.add_argument("--actor", required=True, help="quién observa (persona real, p. ej. coulson)")
    for name in DECISIONS:
        d = sub.add_parser(name)
        d.add_argument("sha256")
        d.add_argument("--actor", required=True)
        d.add_argument("--note", default="")
    a = p.parse_args(argv)
    try:
        if a.backend not in {"db", "jsonl"}:
            raise ModelPinError("backend no válido (db|jsonl)")
        if a.cmd == "import-jsonl":
            with connect() as conn:
                print("importado:", import_jsonl_to_audit_log(conn, JsonlStore.from_env()))
        elif a.backend == "jsonl":
            _run(JsonlStore.from_env(), a)
        else:
            with connect() as conn:
                _run(conn, a)
    except (ModelPinError, OSError, json.JSONDecodeError) as e:
        print("ERROR:", e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
