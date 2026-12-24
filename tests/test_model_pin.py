"""Registro en audit_log del hash observado (TOFU) y de la decisión del dueño."""
import json
from pathlib import Path
from typing import Any

import pytest

from apps.common import model_pin as mp

SHA = "a" * 64


def _tofu(tmp_path: Path, sha: str = SHA, status: str = "unverified") -> Path:
    f = tmp_path / "flux1-dev-fp8.safetensors.tofu"
    f.write_text(json.dumps({"file": "flux1-dev-fp8.safetensors", "sha256": sha, "size": 3,
                             "mtime": 1, "status": status}))
    return f


def test_observe_records_unverified(conn: Any, tmp_path: Path) -> None:
    assert mp.record_observed(conn, _tofu(tmp_path)) == SHA
    assert mp.latest_status(conn, SHA) == "unverified"
    assert mp.is_model_confirmed(conn, SHA) is False


def test_confirm_requires_prior_observation(conn: Any) -> None:
    with pytest.raises(mp.ModelPinError, match="no fue observado"):
        mp.record_decision(conn, SHA, "confirmed", "dueno")


def test_confirm_and_reject_flow_is_append_only(conn: Any, tmp_path: Path) -> None:
    mp.record_observed(conn, _tofu(tmp_path))
    mp.record_decision(conn, SHA, "confirmed", "dueno", "coincide con HF")
    assert mp.is_model_confirmed(conn, SHA) is True
    mp.record_decision(conn, SHA, "rejected", "dueno", "revisado de nuevo")
    assert mp.latest_status(conn, SHA) == "rejected" and not mp.is_model_confirmed(conn, SHA)
    n = conn.execute("SELECT count(*) AS n FROM audit_log WHERE entity = %s",
                     (mp.ENTITY,)).fetchone()["n"]
    assert n == 3  # observed + confirmed + rejected: ninguna fila se modifica


def test_decision_needs_a_person(conn: Any, tmp_path: Path) -> None:
    mp.record_observed(conn, _tofu(tmp_path))
    for actor in ("", "  ", "server", "worker"):
        with pytest.raises(mp.ModelPinError, match="persona"):
            mp.record_decision(conn, SHA, "confirmed", actor)
    assert mp.latest_status(conn, SHA) == "unverified"


def test_require_model_confirmed_blocks_until_owner_confirms(conn: Any, tmp_path: Path) -> None:
    with pytest.raises(mp.ModelNotConfirmed, match="nunca observado"):
        mp.require_model_confirmed(conn, SHA)
    mp.record_observed(conn, _tofu(tmp_path))
    with pytest.raises(mp.ModelNotConfirmed, match="unverified"):
        mp.require_model_confirmed(conn, SHA)
    mp.record_decision(conn, SHA, "confirmed", "dueno")
    mp.require_model_confirmed(conn, SHA)  # ya no lanza
    mp.record_decision(conn, SHA, "rejected", "dueno")
    with pytest.raises(mp.ModelNotConfirmed, match="rejected"):
        mp.require_model_confirmed(conn, SHA)


def test_new_observe_after_confirm_returns_to_unverified(conn: Any, tmp_path: Path) -> None:
    mp.record_observed(conn, _tofu(tmp_path))
    mp.record_decision(conn, SHA, "confirmed", "dueno")
    mp.require_model_confirmed(conn, SHA)
    mp.record_observed(conn, _tofu(tmp_path))  # el modelo se volvió a observar (p. ej. cambió el archivo)
    assert mp.latest_status(conn, SHA) == "unverified"
    with pytest.raises(mp.ModelNotConfirmed):
        mp.require_model_confirmed(conn, SHA)


def test_observer_cannot_confirm_or_reject(conn: Any, tmp_path: Path) -> None:
    mp.record_observed(conn, _tofu(tmp_path), actor="ana")
    for decision in ("confirmed", "rejected"):
        with pytest.raises(mp.ModelPinError, match="no puede ser quien registró"):
            mp.record_decision(conn, SHA, decision, "ana")
    mp.record_decision(conn, SHA, "confirmed", "beto")  # otra persona sí
    assert mp.is_model_confirmed(conn, SHA)


def test_contract_guard_is_exported_for_dataset_training_and_real_assets() -> None:
    # Contrato: estos flujos deben importar y llamar a esta guarda antes de usar el checkpoint.
    assert "require_model_confirmed" in mp.__all__ and "ModelNotConfirmed" in mp.__all__
    assert issubclass(mp.ModelNotConfirmed, mp.ModelPinError)
    docs = (Path(__file__).resolve().parents[1] / "docs" / "imagen-comfyui.md").read_text()
    assert "require_model_confirmed" in docs


def test_invalid_inputs(conn: Any, tmp_path: Path) -> None:
    with pytest.raises(mp.ModelPinError):
        mp.record_observed(conn, _tofu(tmp_path, sha="xyz"))
    with pytest.raises(mp.ModelPinError, match="unverified"):
        mp.record_observed(conn, _tofu(tmp_path, status="verified"))
    mp.record_observed(conn, _tofu(tmp_path))
    with pytest.raises(mp.ModelPinError, match="decisión"):
        mp.record_decision(conn, SHA, "maybe", "dueno")


def test_cli_observe_confirm(db_url: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("POSTGRES_URL", db_url)
    assert mp.main(["observe", str(_tofu(tmp_path)), "--actor", "coulson"]) == 0
    assert mp.main(["confirm", SHA, "--actor", "coulson"]) == 1  # el observador no confirma
    assert mp.main(["confirm", SHA, "--actor", "dueno", "--note", "ok"]) == 0
    assert mp.main(["confirm", "b" * 64, "--actor", "dueno"]) == 1  # no observado
    assert mp.main(["observe", str(tmp_path / "no-existe.tofu"), "--actor", "coulson"]) == 1
    with pytest.raises(SystemExit):  # --actor es obligatorio en el CLI
        mp.main(["observe", str(_tofu(tmp_path))])


def test_observe_records_real_actor_and_rejects_empty(conn: Any, tmp_path: Path) -> None:
    mp.record_observed(conn, _tofu(tmp_path), actor=" coulson ")
    row = conn.execute("SELECT actor FROM audit_log WHERE action = 'model.hash_observed'").fetchone()
    assert row["actor"] == "coulson"
    with pytest.raises(mp.ModelPinError, match="quién observa"):
        mp.record_observed(conn, _tofu(tmp_path), actor="  ")
    with pytest.raises(mp.ModelPinError, match="no puede ser quien registró"):
        mp.record_decision(conn, SHA, "confirmed", "coulson")
