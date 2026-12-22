"""Los workflows que construyen la imagen de ComfyUI liberan disco antes; CI la construye solo si cambia."""
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CI = (REPO / ".github" / "workflows" / "ci.yml").read_text()
PUBLISH = (REPO / ".github" / "workflows" / "publish-comfyui.yml").read_text()
FREE = (REPO / "infra" / "scripts" / "free_disk.sh").read_text()


def test_free_disk_script_cleans_and_reports() -> None:
    for p in ("/usr/share/dotnet", "/usr/local/lib/android", "/opt/ghc",
              "/opt/hostedtoolcache/CodeQL", "docker image prune -af"):
        assert p in FREE, p
    assert FREE.count("df -h /") == 2  # antes y después
    assert "rm -rf ." not in FREE and "$GITHUB_WORKSPACE" not in FREE


def test_both_workflows_free_disk_before_building_comfyui() -> None:
    for text in (CI, PUBLISH):
        assert "infra/scripts/free_disk.sh" in text
    assert PUBLISH.index("free_disk.sh") < PUBLISH.index("docker build")
    assert CI.index("free_disk.sh") < CI.index("-f infra/comfyui-docker/Dockerfile")


def test_ci_builds_comfyui_only_when_it_changes() -> None:
    assert "steps.comfy.outputs.build == 'true'" in CI
    assert "infra/comfyui-docker/" in CI and "workflows/comfy_nodes/" in CI


def test_section7_guards_still_run_in_both_workflows() -> None:
    assert "check_forbidden_nodes.sh" in CI and "check_forbidden_nodes.sh" in PUBLISH
    assert "ai_generated_watermark/__init__.py" in PUBLISH
