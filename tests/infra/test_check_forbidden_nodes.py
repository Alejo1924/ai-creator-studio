"""El guardia de la sección 7.2 debe fallar con un nodo de face swap en cada archivo vigilado."""
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "infra" / "scripts" / "check_forbidden_nodes.sh"

FILES = [
    "infra/comfyui-docker/Dockerfile",
    "infra/comfyui-docker/install_nodes.sh",
    "infra/comfyui-docker/custom_nodes.txt",
    "infra/comfyui-docker/start.sh",
    "infra/docker/app.Dockerfile",
    "requirements.txt",
    "requirements-dev.txt",
    "workflows/ejemplo.json",
]


def _run(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPT), str(root)], capture_output=True, text=True, check=False
    )


@pytest.fixture()
def tree(tmp_path: Path) -> Path:
    for rel in FILES:
        dest = tmp_path / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        src = REPO / rel
        if src.exists():
            shutil.copy(src, dest)
        else:
            dest.write_text("{}\n")
    return tmp_path


def test_repo_limpio_pasa(tree: Path) -> None:
    assert _run(tree).returncode == 0


@pytest.mark.parametrize("rel", FILES)
def test_nodo_prohibido_falla(tree: Path, rel: str) -> None:
    with (tree / rel).open("a") as fh:
        fh.write("\nComfyUI-ReActor\n")
    res = _run(tree)
    assert res.returncode == 1
    assert rel in res.stderr


@pytest.mark.parametrize("name", ["ReActor", "InstantID", "PuLID", "FaceSwap"])
def test_start_sh_con_clone_de_nodo_prohibido_falla(tree: Path, name: str) -> None:
    start = tree / "infra/comfyui-docker/start.sh"
    # Una línea futura, distinta de `pattern=`, que clona un nodo prohibido.
    start.write_text(
        start.read_text()
        + f"\ngit clone https://github.com/ejemplo/ComfyUI-{name} custom_nodes/{name}\n"
    )
    res = _run(tree)
    assert res.returncode == 1
    assert "start.sh" in res.stderr


def test_start_sh_real_conserva_su_linea_pattern(tree: Path) -> None:
    text = (tree / "infra/comfyui-docker/start.sh").read_text()
    assert any(ln.lstrip().startswith("pattern=") for ln in text.splitlines())
    assert _run(tree).returncode == 0


def test_comentarios_se_ignoran(tree: Path) -> None:
    with (tree / "requirements.txt").open("a") as fh:
        fh.write("\n# prohibido: reactor / faceswap\n")
    assert _run(tree).returncode == 0
