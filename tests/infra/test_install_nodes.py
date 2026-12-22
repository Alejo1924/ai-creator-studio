"""install_nodes.sh: lista vacía/solo comentarios sale 0; línea sin @commit sale 1."""
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "infra" / "comfyui-docker" / "install_nodes.sh"


def _run(lst: Path, dest: Path) -> subprocess.CompletedProcess[str]:
    dest.mkdir(exist_ok=True)
    return subprocess.run(
        ["bash", str(SCRIPT), str(lst), str(dest)],
        capture_output=True, text=True, timeout=60, check=False,
    )


def test_lista_solo_comentarios_sale_0(tmp_path: Path) -> None:
    lst = tmp_path / "custom_nodes.txt"
    lst.write_text("# solo comentarios\n\n   # otro\n")
    assert _run(lst, tmp_path / "nodes").returncode == 0


def test_lista_real_del_repo_sale_0(tmp_path: Path) -> None:
    repo_list = SCRIPT.parent / "custom_nodes.txt"
    assert _run(repo_list, tmp_path / "nodes").returncode == 0


def test_lista_vacia_sale_0(tmp_path: Path) -> None:
    lst = tmp_path / "custom_nodes.txt"
    lst.write_text("")
    assert _run(lst, tmp_path / "nodes").returncode == 0


def test_linea_sin_commit_sale_1(tmp_path: Path) -> None:
    lst = tmp_path / "custom_nodes.txt"
    lst.write_text("# nodos\nhttps://example.invalid/algun/nodo.git\n")
    res = _run(lst, tmp_path / "nodes")
    assert res.returncode == 1
    assert "@commit" in res.stderr


@pytest.mark.skipif(shutil.which("git") is None, reason="git no disponible")
def test_nodo_con_commit_se_instala(tmp_path: Path) -> None:
    src = tmp_path / "nodo-ejemplo"
    src.mkdir()
    (src / "__init__.py").write_text("NODE_CLASS_MAPPINGS = {}\n")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", "-C", str(src)]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "x"], check=True)
    sha = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True,
                         check=True).stdout.strip()
    lst = tmp_path / "custom_nodes.txt"
    lst.write_text(f"file://{src}@{sha}\n")
    res = _run(lst, tmp_path / "nodes")
    assert res.returncode == 0, res.stderr
    assert (tmp_path / "nodes" / "nodo-ejemplo" / "__init__.py").is_file()
