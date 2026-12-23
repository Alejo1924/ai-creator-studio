"""Prueba de humo sin GPU: triton falso solo en CI, nunca dentro de la imagen."""
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
D = REPO / "infra" / "comfyui-docker"
STUBS = D / "ci_stubs"
DOCKERFILE = (D / "Dockerfile").read_text()
SMOKE = (REPO / "infra" / "scripts" / "smoke_comfyui.sh").read_text()
PUBLISH = (REPO / ".github" / "workflows" / "publish-comfyui.yml").read_text()


def test_stub_triton_raises_importerror() -> None:
    env = {**os.environ, "PYTHONPATH": str(STUBS)}
    res = subprocess.run([sys.executable, "-c", "import triton"], env=env,
                         capture_output=True, text=True, check=False)
    assert res.returncode != 0
    assert "ImportError" in res.stderr and "ModuleNotFoundError" not in res.stderr


def test_stub_is_never_copied_into_the_image() -> None:
    assert "ci_stubs" not in DOCKERFILE
    assert "PYTHONPATH" not in DOCKERFILE


def test_smoke_mounts_stub_read_only_and_runs_cpu_quick_test() -> None:
    assert "/ci_stubs:ro" in SMOKE and "PYTHONPATH=/ci_stubs" in SMOKE
    assert "main.py --cpu --quick-test-for-ci" in SMOKE


def test_publish_uses_the_smoke_script_before_push() -> None:
    assert PUBLISH.index("smoke_comfyui.sh") < PUBLISH.index("docker push")


def test_constraints_pin_kitchen_and_fix_h11_conflict() -> None:
    text = (D / "constraints.txt").read_text()
    assert "comfy-kitchen==0.2.44" in text and "httpcore>=1.0.9" in text and "h11>=0.16" in text
    assert "constraints.txt" in DOCKERFILE


def test_publish_ghcr_permissions_login_and_tags() -> None:
    assert PUBLISH.count("packages: write") >= 2 and PUBLISH.count("contents: read") >= 2
    assert "username: ${{ github.actor }}" in PUBLISH
    assert "password: ${{ secrets.GITHUB_TOKEN }}" in PUBLISH
    assert "${GITHUB_REPOSITORY_OWNER,,}" in PUBLISH  # minúsculas
    assert "org.opencontainers.image.source=" in PUBLISH
    assert "sha-${GITHUB_SHA::7}" in PUBLISH
    assert PUBLISH.index("smoke_comfyui.sh") < PUBLISH.index("docker push")


def test_watermark_still_required_in_image() -> None:
    assert "ai_generated_watermark/__init__.py" in DOCKERFILE
