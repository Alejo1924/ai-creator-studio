"""La imagen de la app debe incluir el código que ejecutan api y worker."""
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DOCKERFILE = (REPO / "infra" / "docker" / "app.Dockerfile").read_text()


def test_dockerfile_copies_code_dirs() -> None:
    for d in ("apps", "core", "db", "workflows"):
        assert f"COPY {d} ./{d}" in DOCKERFILE, d


def test_dockerfile_checks_imports_at_build() -> None:
    assert "import apps.api.main, apps.worker.main" in DOCKERFILE


def test_entrypoint_modules_exist() -> None:
    assert (REPO / "apps" / "api" / "main.py").is_file()
    assert (REPO / "apps" / "worker" / "main.py").is_file()


def test_dockerignore_does_not_exclude_code() -> None:
    lines = {ln.strip().rstrip("/") for ln in (REPO / ".dockerignore").read_text().splitlines()}
    assert not lines & {"apps", "core", "db", "workflows", "*.py"}
