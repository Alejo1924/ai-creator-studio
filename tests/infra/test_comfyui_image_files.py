"""La imagen de ComfyUI debe traer ComfyUI instalado, logs a archivo+stdout y healthcheck."""
from pathlib import Path

D = Path(__file__).resolve().parents[2] / "infra" / "comfyui-docker"
DOCKERFILE = (D / "Dockerfile").read_text()
START = (D / "start.sh").read_text()


def test_comfyui_installed_in_image_and_pinned() -> None:
    assert "git clone https://github.com/comfyanonymous/ComfyUI.git" in DOCKERFILE
    assert "pip install -r ${COMFYUI_DIR}/requirements.txt" in DOCKERFILE
    assert "ARG COMFYUI_REF=master" not in DOCKERFILE and "ARG COMFYUI_REF=v" in DOCKERFILE


def test_healthcheck_on_8188() -> None:
    assert "HEALTHCHECK" in DOCKERFILE and "/system_stats" in DOCKERFILE and "8188" in DOCKERFILE


def test_logs_to_file_and_stdout() -> None:
    assert "tee -a" in START and "comfyui.log" in START


def test_no_models_in_image_and_watermark_required() -> None:
    assert ".safetensors" not in DOCKERFILE
    assert "ai_generated_watermark" in DOCKERFILE and "ai_generated_watermark" in START


def test_start_blocks_face_swap_nodes() -> None:
    assert "reactor" in START and "instantid" in START and "exit 1" in START
