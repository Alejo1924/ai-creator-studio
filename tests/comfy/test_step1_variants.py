"""MH-317: A/B multivariante en un solo pod (workflow v2), Gate por prompt, marca única, tope."""
import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar, Self

import pytest
from PIL import Image, ImageDraw

from core.backends import step1
from core.comfy import workflows as wfmod
from tests.comfy.test_runpod_graphql import Gql

REV = "f" * 40


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (400, 300), (90, 100, 110)).save(buf, format="PNG")
    return buf.getvalue()


def _marker(src: Path, out: Path) -> None:
    img = Image.open(src).convert("RGB")
    ImageDraw.Draw(img).rectangle((200, 250, 390, 290), fill=(255, 255, 255))
    img.save(out)


def _no_marker(src: Path, out: Path) -> None:
    out.write_bytes(src.read_bytes())


def test_variants_defaults_and_limits() -> None:
    assert step1.DEFAULT_VARIANT_COUNT == 4
    vs = step1.default_variants(4)
    assert [v.guidance for v in vs] == [2.2, 2.6, 2.8, 3.0] and len({v.seed for v in vs}) == 1
    for bad in (0, 5):
        with pytest.raises(ValueError):
            step1.default_variants(bad)
    for g in (2.1, 3.1, 9.0):
        with pytest.raises(ValueError):
            step1.Variant("x", g)
    with pytest.raises(ValueError):
        step1.Variant("../x", 2.6)


def test_variant_workflow_uses_real_v2_and_keeps_mark() -> None:
    wf = step1.variant_workflow(step1.Variant("g22", 2.2, seed=11))
    guidance = next(n for n in wf.values() if n["class_type"] == "FluxGuidance")
    assert guidance["inputs"]["guidance"] == 2.2
    sampler = next(n for n in wf.values() if n["class_type"] == "KSampler")
    assert sampler["inputs"]["seed"] == 11
    mark = next(n for n in wf.values() if n["class_type"] == wfmod.WATERMARK_CLASS)
    assert mark["inputs"]["text"] == "AI generated"


def test_missing_v2_workflow_aborts_before_any_pod(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(step1, "_WF_DIR", tmp_path)  # carpeta sin v2
    g = Gql()
    with pytest.raises(wfmod.WorkflowError):
        step1.execute(g.api(), "img", tmp_path / "o", model_revision=REV,
                      variants=step1.default_variants(4))
    assert g.queries == []  # ni un solo llamado a RunPod


def test_too_many_variants_rejected(tmp_path: Path) -> None:
    g = Gql()
    five = [step1.Variant(f"v{i}", 2.6) for i in range(5)]
    with pytest.raises(ValueError):
        step1.execute(g.api(), "img", tmp_path / "o", model_revision=REV, variants=five)
    assert g.queries == []


def test_main_variants_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = ["--image", "x", "--out", str(tmp_path / "o")]
    assert step1.main([*out, "--variants", "5"], {"RUNPOD_API_KEY": "k"}) == 2
    assert step1.main(out, {"RUNPOD_API_KEY": "k"}) == 0  # simulacro, sin red: 4 variantes por defecto
    rep = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert rep["mock"] is True and rep["variants"] == ["g22", "g26", "g28", "g30"]
    base = [*out, "--execute"]  # con --execute siguen exigiéndose --owner-approved y el cap
    assert step1.main(base, {"RUNPOD_API_KEY": "k", "HF_MODEL_REVISION": REV}) == 2
    assert step1.main([*base, "--cap-usd", "0.51", "--hf-model-revision", REV],
                      {"RUNPOD_API_KEY": "k"}) == 2  # >0.50 sin --owner-approved


class _FakeClient:
    def __init__(self, *a: Any, **k: Any) -> None:
        self.timeout = 0.0

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *a: object) -> None: ...

    def get(self, path: str) -> Any:
        class R:
            def json(self) -> dict[str, Any]:
                return {"AIGeneratedWatermark": {}, "KSampler": {}}
        return R()


class _FakeBackend:
    calls: ClassVar[list[dict[str, Any]]] = []
    on_run: ClassVar[Any] = None

    def __init__(self, *a: Any, **k: Any) -> None:
        self._client = _FakeClient()

    def run_workflow(self, wf: dict[str, Any], job: Any) -> tuple[None, list[bytes]]:
        _FakeBackend.calls.append(wf)  # el Gate real corre dentro de run_workflow de cada backend
        if _FakeBackend.on_run:
            _FakeBackend.on_run()
        return None, [_png()]


def _patch_pod(monkeypatch: pytest.MonkeyPatch) -> None:
    _FakeBackend.calls = []
    _FakeBackend.on_run = None
    monkeypatch.setattr(step1, "_wait_comfy", lambda *a, **k: None)
    monkeypatch.setattr(step1.httpx, "Client", _FakeClient)
    monkeypatch.setattr(step1, "RunPodPodBackend", _FakeBackend)


def test_execute_four_variants_one_pod_marked_private_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    g = Gql()
    api = g.api()  # el cliente GraphQL (mock) se crea ANTES de sustituir httpx.Client
    _patch_pod(monkeypatch)
    out = tmp_path / "o"
    rep = step1.execute(api, "img", out, model_revision=REV, watermarker=_marker,
                        variants=step1.default_variants(4))
    assert rep["terminated"] and not rep["errors"] and rep["images"] == 4
    guid = [next(n for n in c.values() if n["class_type"] == "FluxGuidance")["inputs"]["guidance"]
            for c in _FakeBackend.calls]
    assert guid == [2.2, 2.6, 2.8, 3.0]  # un run_workflow (y Gate) por variante
    assert sum("deployPod" in q or "podFindAndDeployOnDemand" in q for q in g.queries) == 1  # un pod
    files = sorted(p.name for p in out.glob("step1_*.png"))
    assert files == ["step1_g22_0.png", "step1_g26_0.png", "step1_g28_0.png", "step1_g30_0.png"]
    assert not any(".raw" in p.name for p in out.iterdir())  # sin copias sin marca
    man = json.loads((out / "variants.json").read_text(encoding="utf-8"))
    assert man["workflow"] == "image_sfw_step1_v2" and len(man["images"]) == 4
    assert [i["guidance"] for i in man["images"]] == [2.2, 2.6, 2.8, 3.0]
    assert all(i["seed"] == 7 and len(i["sha256"]) == 64 for i in man["images"])
    assert man["stopped_by_cap"] == [] and "approved" not in str(out)
    assert len(rep["variants"]) == 4


def test_unmarked_variant_aborts_everything_and_pod_is_terminated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    g = Gql()
    api = g.api()
    _patch_pod(monkeypatch)
    out = tmp_path / "o"
    rep = step1.execute(api, "img", out, model_revision=REV, watermarker=_no_marker,
                        variants=step1.default_variants(4))
    assert g.terminated and rep["terminated"] and rep["errors"]
    assert not list(out.glob("step1_*.png")) and not (out / "variants.json").exists()
    assert len(_FakeBackend.calls) == 1  # se detiene en la primera imagen sin marca


def test_stops_and_returns_generated_when_cap_is_near(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    g = Gql()
    api = g.api()
    _patch_pod(monkeypatch)
    clock = {"t": 1000.0}
    monkeypatch.setattr(step1, "time", SimpleNamespace(monotonic=lambda: clock["t"], sleep=lambda s: None))
    _FakeBackend.on_run = lambda: clock.__setitem__("t", clock["t"] + 10_000.0)  # la 1ª variante agota el tiempo
    out = tmp_path / "o"
    rep = step1.execute(api, "img", out, model_revision=REV, watermarker=_marker,
                        variants=step1.default_variants(4))
    assert rep["terminated"] and not rep["errors"] and rep["images"] == 1
    assert rep["stopped_by_cap"] == ["g26", "g28", "g30"]
    assert len(_FakeBackend.calls) == 1  # no se lanzaron más prompts
    man = json.loads((out / "variants.json").read_text(encoding="utf-8"))
    assert [i["variant"] for i in man["images"]] == ["g22"] and man["stopped_by_cap"] == ["g26", "g28", "g30"]
