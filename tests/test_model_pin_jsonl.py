"""Backend JSONL de solo anexar para model_pin (sin BD hasta que exista audit_log)."""
import json
from pathlib import Path
from typing import Any, Self

import pytest

from apps.common import model_pin as mp

SHA = "a" * 64


def _tofu(tmp_path: Path, sha: str = SHA) -> Path:
    f = tmp_path / "flux1-dev-fp8.safetensors.tofu"
    f.write_text(json.dumps({"file": "flux1-dev-fp8.safetensors", "sha256": sha, "size": 3,
                             "mtime": 1, "status": "unverified"}))
    return f


@pytest.fixture
def store(tmp_path: Path) -> mp.JsonlStore:
    return mp.JsonlStore(tmp_path / "model_pin_audit.jsonl")


def _lines(store: mp.JsonlStore) -> list[str]:
    return store.path.read_text().splitlines()


class FakeCursor:
    def __init__(self, row: Any = None) -> None:
        self._row = row

    def fetchone(self) -> Any:
        return self._row


class FakeConn:
    """audit_log mockeado: solo lo que usan audit() y el importador."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> FakeCursor:
        if sql.lstrip().startswith("INSERT"):
            entity, entity_id, action, actor, payload = params
            self.rows.append({"entity": entity, "entity_id": entity_id, "action": action,
                              "actor": actor, "payload": json.loads(payload)})
            return FakeCursor()
        entity, entity_id, action, ts = params
        hit = [r for r in self.rows if (r["entity"], r["entity_id"], r["action"]) == (entity, entity_id, action)
               and r["payload"].get("jsonl_ts") == ts]
        return FakeCursor({"?column?": 1} if hit else None)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *a: object) -> None:
        return None


def test_flow_observe_confirm_reject(store: mp.JsonlStore, tmp_path: Path) -> None:
    assert mp.latest_status(store, SHA) is None and not mp.is_model_confirmed(store, SHA)
    assert mp.record_observed(store, _tofu(tmp_path), actor="ana") == SHA
    assert mp.latest_status(store, SHA) == "unverified" and not mp.is_model_confirmed(store, SHA)
    mp.record_decision(store, SHA, "confirmed", "beto", "coincide con HF")
    assert mp.is_model_confirmed(store, SHA)
    mp.require_model_confirmed(store, SHA)
    mp.record_decision(store, SHA, "rejected", "beto")
    assert mp.latest_status(store, SHA) == "rejected" and not mp.is_model_confirmed(store, SHA)
    with pytest.raises(mp.ModelNotConfirmed, match="rejected"):
        mp.require_model_confirmed(store, SHA)
    assert len(_lines(store)) == 3  # solo se anexa


def test_rules_same_as_db(store: mp.JsonlStore, tmp_path: Path) -> None:
    with pytest.raises(mp.ModelPinError, match="no fue observado"):
        mp.record_decision(store, SHA, "confirmed", "dueno")
    mp.record_observed(store, _tofu(tmp_path), actor="ana")
    for actor in ("", "  ", "server", "worker"):
        with pytest.raises(mp.ModelPinError, match="persona"):
            mp.record_decision(store, SHA, "confirmed", actor)
    with pytest.raises(mp.ModelPinError, match="no puede ser quien registró"):
        mp.record_decision(store, SHA, "confirmed", "ana")
    with pytest.raises(mp.ModelPinError, match="decisión"):
        mp.record_decision(store, SHA, "maybe", "dueno")
    assert mp.latest_status(store, SHA) == "unverified"
    assert len(_lines(store)) == 1  # los rechazos no dejan líneas


def test_new_observe_after_confirm_returns_to_unverified(store: mp.JsonlStore, tmp_path: Path) -> None:
    mp.record_observed(store, _tofu(tmp_path))
    mp.record_decision(store, SHA, "confirmed", "dueno")
    mp.record_observed(store, _tofu(tmp_path))
    with pytest.raises(mp.ModelNotConfirmed):
        mp.require_model_confirmed(store, SHA)


def test_edited_line_breaks_chain_and_fails_closed(store: mp.JsonlStore, tmp_path: Path) -> None:
    mp.record_observed(store, _tofu(tmp_path), actor="ana")
    mp.record_decision(store, SHA, "confirmed", "beto")
    mp.record_decision(store, SHA, "rejected", "beto")
    lines = _lines(store)
    # alguien borra el rechazo y "revive" la confirmación editando la línea 1
    tampered = json.loads(lines[0])
    tampered["actor"] = "otro"
    store.path.write_text("\n".join([json.dumps(tampered), *lines[1:]]) + "\n")
    assert mp.is_model_confirmed(store, SHA) is False
    with pytest.raises(mp.ModelPinError, match="cadena"):
        mp.require_model_confirmed(store, SHA)
    with pytest.raises(mp.ModelPinError, match="cadena"):
        mp.record_decision(store, SHA, "confirmed", "carlos")  # tampoco se puede anexar


def test_forged_confirmation_line_is_not_accepted(store: mp.JsonlStore, tmp_path: Path) -> None:
    mp.record_observed(store, _tofu(tmp_path), actor="ana")
    store.path.write_text(store.path.read_text() + json.dumps(
        {"ts": "2026-01-01T00:00:00+00:00", "entity": mp.ENTITY, "entity_id": SHA,
         "action": "model.hash_confirmed", "actor": "x", "payload": {"status": "confirmed"},
         "prev": "0" * 64}) + "\n")
    assert mp.is_model_confirmed(store, SHA) is False


@pytest.mark.parametrize("content", ["no es json\n", '{"prev": "' + "0" * 64 + '"}', "\n", "[]\n"])
def test_corrupt_file_fails_closed(store: mp.JsonlStore, content: str) -> None:
    store.path.write_text(content)
    assert mp.is_model_confirmed(store, SHA) is False
    with pytest.raises(mp.ModelPinError):
        mp.require_model_confirmed(store, SHA)


def test_invalid_state_line_fails_closed(store: mp.JsonlStore, tmp_path: Path) -> None:
    # confirmación sin observación previa, con cadena formalmente válida
    rec = {"ts": "t", "entity": mp.ENTITY, "entity_id": SHA, "action": "model.hash_confirmed",
           "actor": "dueno", "payload": {"status": "confirmed"}, "prev": "0" * 64}
    store.path.write_text(json.dumps(rec) + "\n")
    assert mp.is_model_confirmed(store, SHA) is False


def test_path_must_be_absolute_and_not_symlink(tmp_path: Path) -> None:
    with pytest.raises(mp.ModelPinError, match="absoluta"):
        mp.JsonlStore(Path("relativo.jsonl"))
    real = tmp_path / "real.jsonl"
    real.write_text("")
    link = tmp_path / "link.jsonl"
    link.symlink_to(real)
    with pytest.raises(mp.ModelPinError, match="symlink"):
        mp.JsonlStore(link)
    with pytest.raises(mp.ModelPinError, match="MODEL_PIN_AUDIT_JSONL"):
        mp.JsonlStore.from_env({})
    assert mp.JsonlStore.from_env({"MODEL_PIN_AUDIT_JSONL": str(real)}).path == real


def test_import_to_audit_log_is_idempotent(store: mp.JsonlStore, tmp_path: Path) -> None:
    mp.record_observed(store, _tofu(tmp_path), actor="ana")
    mp.record_decision(store, SHA, "confirmed", "beto", "ok")
    conn = FakeConn()
    assert mp.import_jsonl_to_audit_log(conn, store) == {"imported": 2, "skipped": 0}  # type: ignore[arg-type]
    assert mp.import_jsonl_to_audit_log(conn, store) == {"imported": 0, "skipped": 2}  # type: ignore[arg-type]
    assert [r["action"] for r in conn.rows] == ["model.hash_observed", "model.hash_confirmed"]
    assert conn.rows[1]["actor"] == "beto" and conn.rows[1]["payload"]["status"] == "confirmed"
    assert mp.is_model_confirmed(store, SHA)  # el JSONL no se toca
    mp.record_decision(store, SHA, "rejected", "beto")  # línea nueva posterior: solo ella entra
    assert mp.import_jsonl_to_audit_log(conn, store) == {"imported": 1, "skipped": 2}  # type: ignore[arg-type]


def test_import_refuses_tampered_file_and_inserts_nothing(store: mp.JsonlStore, tmp_path: Path) -> None:
    mp.record_observed(store, _tofu(tmp_path), actor="ana")
    mp.record_decision(store, SHA, "confirmed", "beto")
    first, second = _lines(store)
    store.path.write_text(second + "\n" + first + "\n")  # orden alterado
    conn = FakeConn()
    with pytest.raises(mp.ModelPinError):
        mp.import_jsonl_to_audit_log(conn, store)  # type: ignore[arg-type]
    assert conn.rows == []


def test_cli_jsonl_backend(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    monkeypatch.setenv("MODEL_PIN_AUDIT_JSONL", str(path))
    monkeypatch.delenv("POSTGRES_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert mp.main(["--backend", "jsonl", "observe", str(_tofu(tmp_path)), "--actor", "coulson"]) == 0
    assert json.loads(path.read_text().splitlines()[0])["actor"] == "coulson"
    assert mp.main(["--backend", "jsonl", "confirm", SHA, "--actor", "coulson"]) == 1
    assert mp.main(["--backend", "jsonl", "confirm", SHA, "--actor", "dueno"]) == 0
    assert mp.main(["--backend", "jsonl", "confirm", "b" * 64, "--actor", "dueno"]) == 1
    monkeypatch.setenv("MODEL_PIN_BACKEND", "jsonl")  # elegir por variable
    assert mp.main(["reject", SHA, "--actor", "otra-persona"]) == 0
    assert mp.latest_status(mp.JsonlStore(path), SHA) == "rejected"
    assert mp.main(["--backend", "nada", "observe", str(_tofu(tmp_path)), "--actor", "coulson"]) == 1
    with pytest.raises(mp.ModelPinError, match="quién observa"):
        mp.record_observed(mp.JsonlStore(path), _tofu(tmp_path), actor=" ")
    assert len(path.read_text().splitlines()) == 3
    monkeypatch.setenv("MODEL_PIN_AUDIT_JSONL", "relativa.jsonl")
    assert mp.main(["confirm", SHA, "--actor", "dueno"]) == 1


def test_cli_import_jsonl(monkeypatch: pytest.MonkeyPatch, store: mp.JsonlStore, tmp_path: Path) -> None:
    mp.record_observed(store, _tofu(tmp_path), actor="ana")
    conn = FakeConn()
    monkeypatch.setenv("MODEL_PIN_AUDIT_JSONL", str(store.path))
    monkeypatch.setattr(mp, "connect", lambda: conn)
    assert mp.main(["import-jsonl"]) == 0
    assert mp.main(["import-jsonl"]) == 0
    assert len(conn.rows) == 1
