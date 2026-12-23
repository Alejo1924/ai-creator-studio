"""La imagen de ComfyUI debe traer ComfyUI instalado, logs a archivo+stdout y healthcheck."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

D = Path(__file__).resolve().parents[2] / "infra" / "comfyui-docker"
DOCKERFILE = (D / "Dockerfile").read_text()
START = (D / "start.sh").read_text()
START_SH = D / "start.sh"


def test_comfyui_installed_in_image_and_pinned() -> None:
    assert "git clone https://github.com/comfyanonymous/ComfyUI.git" in DOCKERFILE
    assert "-r ${COMFYUI_DIR}/requirements.txt" in DOCKERFILE and "pip install" in DOCKERFILE
    assert "ARG COMFYUI_REF=master" not in DOCKERFILE and "ARG COMFYUI_REF=v" in DOCKERFILE


def test_base_image_has_modern_torch_and_is_pinned_by_digest() -> None:
    from_line = next(ln for ln in DOCKERFILE.splitlines() if ln.startswith("FROM "))
    assert "runpod/pytorch:2.8.0-py3.11-cuda12.8" in from_line
    assert "@sha256:" in from_line and "2.4.0" not in from_line
    assert "assert v >= (2, 6)" in DOCKERFILE


def test_healthcheck_on_8188() -> None:
    assert "HEALTHCHECK" in DOCKERFILE and "/system_stats" in DOCKERFILE and "8188" in DOCKERFILE


def test_logs_to_file_and_stdout() -> None:
    assert "tee -a" in START and "comfyui.log" in START


def test_no_models_in_image_and_watermark_required() -> None:
    assert ".safetensors" not in DOCKERFILE
    assert "ai_generated_watermark" in DOCKERFILE and "ai_generated_watermark" in START


def test_start_blocks_face_swap_nodes() -> None:
    assert "reactor" in START and "instantid" in START and "exit 1" in START


# --- Comportamiento real de start.sh (con un ComfyUI falso) ---------------------------------
def _run_start(
    tmp_path: Path,
    nodes: list[str],
    with_watermark: bool = True,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    comfy = tmp_path / "ComfyUI"
    (comfy / "custom_nodes").mkdir(parents=True)
    for n in nodes:
        (comfy / "custom_nodes" / n).mkdir()
    if with_watermark:
        wm = comfy / "custom_nodes" / "ai_generated_watermark"
        wm.mkdir(exist_ok=True)
        (wm / "__init__.py").write_text("")
    # ComfyUI falso: start.sh hace `exec python main.py ...` dentro de COMFYUI_DIR.
    (comfy / "main.py").write_text('print("FAKE_COMFY_STARTED")\n')
    env = {
        **os.environ,
        "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}",
        "COMFYUI_DIR": str(comfy),
        "LOG_DIR": str(tmp_path / "logs"),
        "PORT": "8188",
        **(extra_env or {}),
    }
    return subprocess.run(
        ["bash", str(START_SH)], env=env, capture_output=True, text=True, timeout=60, check=False
    )


def test_start_positive_control_launches_comfy_and_logs(tmp_path: Path) -> None:
    res = _run_start(tmp_path, [])
    assert res.returncode == 0, res.stdout + res.stderr
    assert "FAKE_COMFY_STARTED" in res.stdout
    assert "FAKE_COMFY_STARTED" in (tmp_path / "logs" / "comfyui.log").read_text()


@pytest.mark.parametrize(
    "bad",
    ["ComfyUI-ReActor", "ComfyUI_InstantID", "PuLID_ComfyUI", "comfyui-reactor-node", "ComfyUI-FaceSwap"],
)
def test_start_aborts_on_face_swap_nodes(tmp_path: Path, bad: str) -> None:
    res = _run_start(tmp_path, [bad])
    assert res.returncode != 0
    assert "FAKE_COMFY_STARTED" not in res.stdout


def _models(tmp_path: Path, content: bytes = b"modelo de prueba") -> tuple[Path, str]:
    root = tmp_path / "models"
    (root / "checkpoints").mkdir(parents=True)
    (root / "checkpoints" / "flux1-dev-fp8.safetensors").write_bytes(content)
    return root, hashlib.sha256(content).hexdigest()


def test_model_hash_match_launches_and_caches(tmp_path: Path) -> None:
    root, digest = _models(tmp_path)
    env = {"MODELS_ROOT": str(root), "FLUX_FP8_SHA256": digest.upper()}
    res = _run_start(tmp_path, [], extra_env=env)
    assert res.returncode == 0, res.stdout
    assert "FAKE_COMFY_STARTED" in res.stdout and "Modelo verificado" in res.stdout
    assert (root / "checkpoints" / "flux1-dev-fp8.safetensors.verified").is_file()


def test_verified_cache_key_has_hash_size_mtime(tmp_path: Path) -> None:
    root, digest = _models(tmp_path)
    ckpt = root / "checkpoints" / "flux1-dev-fp8.safetensors"
    res = _run_start(tmp_path, [], extra_env={"MODELS_ROOT": str(root), "FLUX_FP8_SHA256": digest})
    assert res.returncode == 0
    parts = (root / "checkpoints" / "flux1-dev-fp8.safetensors.verified").read_text().strip().split(":")
    assert parts == [digest, str(ckpt.stat().st_size), str(int(ckpt.stat().st_mtime))]


def test_changed_mtime_forces_reverification(tmp_path: Path) -> None:
    root, digest = _models(tmp_path)
    ckpt = root / "checkpoints" / "flux1-dev-fp8.safetensors"
    env = {"MODELS_ROOT": str(root), "FLUX_FP8_SHA256": digest}
    assert _run_start(tmp_path, [], extra_env=env).returncode == 0
    os.utime(ckpt, (1_000_000_000, 1_000_000_000))  # misma sustancia, otra fecha
    res = _run_start_again(tmp_path, env)
    assert "Verificando sha256" in res.stdout  # la caché ya no vale


def _run_start_again(tmp_path: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    # Segunda ejecución sobre el mismo árbol (el ComfyUI falso ya existe).
    full = {
        **os.environ,
        "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}",
        "COMFYUI_DIR": str(tmp_path / "ComfyUI"),
        "LOG_DIR": str(tmp_path / "logs"),
        "PORT": "8188",
        **env,
    }
    return subprocess.run(["bash", str(START_SH)], env=full, capture_output=True, text=True,
                          timeout=60, check=False)


def test_tofu_observes_without_verifying(tmp_path: Path) -> None:
    root, digest = _models(tmp_path)
    ck = root / "checkpoints"
    env = {"MODELS_ROOT": str(root), "FLUX_FP8_SHA256": "", "FLUX_FP8_TOFU": "1"}
    res = _run_start(tmp_path, [], extra_env=env)
    assert res.returncode == 0, res.stdout
    assert f"sha256 observado={digest}" in res.stdout and "NO VERIFICADO" in res.stdout
    assert "FAKE_COMFY_STARTED" in res.stdout
    data = json.loads((ck / "flux1-dev-fp8.safetensors.tofu").read_text())
    assert data["sha256"] == digest and data["status"] == "unverified"
    assert not (ck / "flux1-dev-fp8.safetensors.verified").exists()  # TOFU nunca crea .verified
    # segunda vez: reutiliza el hash observado (no recalcula)
    res2 = _run_start_again(tmp_path, env)
    assert "calculando sha256" not in res2.stdout and digest in res2.stdout


def test_tofu_warns_and_overwrites_when_mtime_changes(tmp_path: Path) -> None:
    root, digest = _models(tmp_path)
    ckpt = root / "checkpoints" / "flux1-dev-fp8.safetensors"
    env = {"MODELS_ROOT": str(root), "FLUX_FP8_SHA256": "", "FLUX_FP8_TOFU": "1"}
    assert _run_start(tmp_path, [], extra_env=env).returncode == 0
    ckpt.write_bytes(b"otro contenido distinto")  # cambia contenido, tamaño y mtime
    new_digest = hashlib.sha256(b"otro contenido distinto").hexdigest()
    res = _run_start_again(tmp_path, env)
    assert "AVISO" in res.stdout and "SOBRESCRIBE" in res.stdout and digest in res.stdout
    data = json.loads((root / "checkpoints" / "flux1-dev-fp8.safetensors.tofu").read_text())
    assert data["sha256"] == new_digest and data["status"] == "unverified"


def test_strict_warns_when_verified_cache_is_stale(tmp_path: Path) -> None:
    root, digest = _models(tmp_path)
    ckpt = root / "checkpoints" / "flux1-dev-fp8.safetensors"
    env = {"MODELS_ROOT": str(root), "FLUX_FP8_SHA256": digest}
    assert _run_start(tmp_path, [], extra_env=env).returncode == 0
    os.utime(ckpt, (1_000_000_000, 1_000_000_000))
    res = _run_start_again(tmp_path, env)
    assert "AVISO: el modelo cambió" in res.stdout and res.returncode == 0


def test_tofu_off_by_default_keeps_warning(tmp_path: Path) -> None:
    root, _ = _models(tmp_path)
    res = _run_start(tmp_path, [], extra_env={"MODELS_ROOT": str(root), "FLUX_FP8_SHA256": ""})
    assert "NO se verifica" in res.stdout
    assert not (root / "checkpoints" / "flux1-dev-fp8.safetensors.tofu").exists()


def test_strict_hash_wins_over_tofu(tmp_path: Path) -> None:
    root, _ = _models(tmp_path)
    env = {"MODELS_ROOT": str(root), "FLUX_FP8_SHA256": "0" * 64, "FLUX_FP8_TOFU": "1"}
    res = _run_start(tmp_path, [], extra_env=env)
    assert res.returncode != 0 and "NO coincide" in res.stdout
    assert not (root / "checkpoints" / "flux1-dev-fp8.safetensors.tofu").exists()


def test_docs_pin_hf_revision_and_state_tofu_rule() -> None:
    docs = (D.parents[1] / "docs" / "imagen-comfyui.md").read_text()
    assert "HF_MODEL_REVISION" in docs and "resolve/main" not in docs.replace("nunca `resolve/main`", "")
    assert "no se usa para dataset, entrenamiento ni assets reales" in docs


def test_model_hash_mismatch_aborts(tmp_path: Path) -> None:
    root, _ = _models(tmp_path)
    env = {"MODELS_ROOT": str(root), "FLUX_FP8_SHA256": "0" * 64}
    res = _run_start(tmp_path, [], extra_env=env)
    assert res.returncode != 0
    assert "NO coincide" in res.stdout and "FAKE_COMFY_STARTED" not in res.stdout


def test_model_hash_unset_warns_and_launches(tmp_path: Path) -> None:
    root, _ = _models(tmp_path)
    res = _run_start(tmp_path, [], extra_env={"MODELS_ROOT": str(root), "FLUX_FP8_SHA256": ""})
    assert res.returncode == 0
    assert "NO se verifica" in res.stdout and "FAKE_COMFY_STARTED" in res.stdout


def test_start_aborts_without_watermark_node(tmp_path: Path) -> None:
    res = _run_start(tmp_path, [], with_watermark=False)
    assert res.returncode != 0
    assert "FAKE_COMFY_STARTED" not in res.stdout
