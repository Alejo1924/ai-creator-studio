"""Nodo de watermark en el arranque del pod, comprobación de /object_info y guardado solo con marca."""
import base64
import hashlib
import re
import shlex
from pathlib import Path
from typing import Any, Self

import pytest

from core.backends import step1
from tests.comfy.test_runpod_graphql import Gql


def test_bundle_matches_repo_files_and_start_command_roundtrips() -> None:
    b = step1.node_bundle()
    assert set(b) == {"__init__.py", "stamp.py"}
    for name, item in b.items():
        raw = (step1.NODE_DIR / name).read_bytes()
        assert item["sha256"] == hashlib.sha256(raw).hexdigest()
        assert base64.b64decode(item["b64"]) == raw
    cmd = step1.start_command(b)
    inner = shlex.split(cmd)
    assert inner[:2] == ["bash", "-c"]
    script = inner[2]
    assert "base64 -d > /workspace/ComfyUI/custom_nodes/ai_generated_watermark/__init__.py" in script
    assert "stamp.py" in script and "flux1-dev-fp8.safetensors" in script
    assert script.endswith("exec python main.py --listen 0.0.0.0 --port 8188")
    assert script.startswith("command -v bash curl base64 git python")  # aborta si falta algo
    assert "git clone --depth 1 --branch v0.49.0 https://github.com/comfyanonymous/ComfyUI" in script
    assert "DESCARGA_MODELO_FALLO_HTTP_$code" in script and "[ \"$code\" = 200 ]" in script
    assert "HF_TOKEN" not in script and "Authorization" not in script  # sin tokens en el comando
    assert script.index("git clone") < script.index("base64 -d") < script.index("curl -sSL")
    for item in b.values():
        assert item["b64"] in script
    with pytest.raises(ValueError):
        step1.start_command(b, "/x; rm -rf /")


def test_missing_node_aborts_before_creating_any_pod(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(step1, "NODE_DIR", tmp_path)  # sin archivos del nodo
    g = Gql()
    with pytest.raises(FileNotFoundError):
        step1.execute(g.api(), "img", tmp_path / "o")
    assert g.queries == []  # ni un solo llamado a RunPod


def test_graphql_create_includes_start_command_only_when_set() -> None:
    g = Gql()
    api = g.api()
    api.create_pod("n", "img")
    assert "dockerArgs" not in g.queries[0]
    api.docker_args = step1.start_command(step1.node_bundle())
    api.create_pod("n", "img")
    assert "dockerArgs" in g.queries[1] and "volumeInGb: 0" in g.queries[1]


def test_object_info_must_have_watermark_node_and_no_face_swap() -> None:
    step1.check_pod_nodes({"AIGeneratedWatermark": {}, "KSampler": {}})
    with pytest.raises(RuntimeError, match="no está cargado"):
        step1.check_pod_nodes({"KSampler": {}})
    for bad in ("ReActorFaceSwap", "InstantID", "PulidFluxApply", "FaceFusion", "IPAdapterAdvanced"):
        with pytest.raises(RuntimeError, match="face swap"):
            step1.check_pod_nodes({"AIGeneratedWatermark": {}, bad: {}})


def test_only_the_marked_copy_is_kept(tmp_path: Path) -> None:
    dest = tmp_path / "step1_0.png"

    def good(src: Path, out: Path) -> None:
        assert src.read_bytes() == b"raw"
        out.write_bytes(b"marked")

    step1.mark_and_save(b"raw", dest, good)
    assert dest.read_bytes() == b"marked"
    assert not any(".raw" in p.name for p in tmp_path.iterdir())  # sin copia sin marca

    dest2 = tmp_path / "step1_1.png"

    def boom(src: Path, out: Path) -> None:
        out.write_bytes(b"parcial")
        raise RuntimeError("ffmpeg falló")

    with pytest.raises(RuntimeError):
        step1.mark_and_save(b"raw", dest2, boom)
    assert not dest2.exists()
    assert not any(".raw" in p.name for p in tmp_path.iterdir())


def test_object_info_failure_in_work_terminates_pod_without_images(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si el nodo no cargó, work() falla antes del prompt y run_pod_with_cap apaga el pod."""
    g = Gql()
    seen: dict[str, Any] = {}

    def fake_wait(url: str, timeout_s: float, poll_s: float = 5.0) -> None:
        seen["url"] = url

    class FakeClient:
        def __init__(self, *a: Any, **k: Any) -> None: ...
        def __enter__(self) -> Self:
            return self
        def __exit__(self, *a: object) -> None: ...
        def get(self, path: str) -> Any:
            class R:
                def json(self) -> dict[str, Any]:
                    return {"KSampler": {}}  # sin AIGeneratedWatermark
            return R()

    api = g.api()  # el cliente GraphQL (mock) se crea ANTES de sustituir httpx.Client
    monkeypatch.setattr(step1, "_wait_comfy", fake_wait)
    monkeypatch.setattr(step1.httpx, "Client", FakeClient)
    rep = step1.execute(api, "img", tmp_path / "o")
    assert g.terminated and rep["terminated"] and rep["images"] is None
    assert any("no está cargado" in e for e in rep["errors"])
    assert not (tmp_path / "o").exists() or not list((tmp_path / "o").glob("step1_*"))
    assert re.fullmatch(r"[0-9a-f]{64}", rep["node_sha256"]["stamp.py"])


@pytest.mark.parametrize("ext", ["png", "jpg"])
def test_mark_and_save_real_ffmpeg_verifies_by_pixels(tmp_path: Path, ext: str) -> None:
    import shutil
    import subprocess

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("sin ffmpeg")
    raw = tmp_path / f"a.{ext}"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=640x480",
                    "-frames:v", "1", str(raw)], check=True)
    dest = tmp_path / f"b.{ext}"
    step1.mark_and_save(raw.read_bytes(), dest)
    assert dest.is_file()
    assert step1.verify_image_marked(raw, dest)
    assert not step1.verify_image_marked(raw, raw)  # sin marca => no verifica
