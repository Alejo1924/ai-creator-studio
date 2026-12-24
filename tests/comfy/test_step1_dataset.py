"""MH-295 tramo A: dataset de variaciones SFW (lotes de 8) en un pod, con mocks (sin GPU)."""
import io
import json
import shlex
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar, Self

import pytest
import yaml
from PIL import Image, ImageDraw

from core.backends import step1
from core.compliance.blocklist import find_violations
from core.prompts import TEMPLATES_DIR
from tests.comfy.test_runpod_graphql import Gql

REV = "a" * 40
SHA = "b" * 64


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


def test_parse_ids_ranges_and_limits() -> None:
    assert step1.parse_dataset_ids("v01-v08") == [f"v{i:02d}" for i in range(1, 9)]
    assert step1.parse_dataset_ids("v03, v01,v10-v12,v03") == ["v03", "v01", "v10", "v11", "v12"]
    for bad in ("", "v01-v09", "v00", "v25", "v05-v03", "x1", "v01-", "v1", "../v01"):
        with pytest.raises(ValueError):
            step1.parse_dataset_ids(bad)


def test_parse_ids_accepts_ref_ids_and_mixes_and_rejects_unknown() -> None:
    assert step1.parse_dataset_ids("ref_front,ref_back") == ["ref_front", "ref_back"]
    assert step1.parse_dataset_ids("v01-v03,ref_back,v02,ref_front") == [
        "v01", "v02", "v03", "ref_back", "ref_front"]
    for bad in ("ref_side", "ref_front-ref_back", "REF_FRONT", "ref_front;rm", "v01,ref_x",
                "v01-v08,ref_front"):  # esta última: 9 ids > lote de 8
        with pytest.raises(ValueError):
            step1.parse_dataset_ids(bad)


def test_ref_items_from_yaml_pass_blocklist_with_stable_seeds() -> None:
    y = yaml.safe_load((TEMPLATES_DIR / "ariana_images.yaml").read_text("utf-8"))
    by_id = {v["id"]: v for v in y["dataset"]["variations"]}
    items = step1.dataset_items(["ref_front", "ref_back", "v01"])
    assert [i.id for i in items] == ["ref_front", "ref_back", "v01"]
    assert items[0].prompt == " ".join(by_id["ref_front"]["prompt"].split())
    for it in items:
        assert "adult woman in her late twenties" in it.prompt
        assert find_violations(it.prompt) == [] and find_violations(it.caption) == []
        job = step1.dataset_job(it)
        assert job.content_rating == "sfw" and (job.apparent_age_min or 0) >= 28
    order = [v["id"] for v in y["dataset"]["variations"]]
    assert items[0].seed == 5000 + order.index("ref_front") and items[2].seed == 1001
    with pytest.raises(ValueError):
        step1.dataset_items(["ref_unknown"])  # id desconocido: error antes de cualquier pod


def test_items_come_only_from_yaml_and_pass_blocklist() -> None:
    y = yaml.safe_load((TEMPLATES_DIR / "ariana_images.yaml").read_text("utf-8"))
    by_id = {v["id"]: v for v in y["dataset"]["variations"]}
    items = step1.dataset_items(step1.parse_dataset_ids("v01-v08"))
    assert len(items) == 8
    for it in items:
        assert it.prompt == " ".join(by_id[it.id]["prompt"].split())
        assert it.caption == " ".join(by_id[it.id]["caption"].split())
        assert "adult woman in her late twenties" in it.prompt and "pers0na_ai" not in it.caption
        assert find_violations(it.prompt) == [] and find_violations(it.caption) == []
        job = step1.dataset_job(it)
        assert job.content_rating == "sfw" and (job.apparent_age_min or 0) >= 28
    assert len({it.seed for it in items}) == 8


def test_workflow_defaults_to_guidance_26_and_mark_stays() -> None:
    it = step1.dataset_items(["v01"])[0]
    wf = step1.dataset_workflow(it)
    g = next(n for n in wf.values() if n["class_type"] == "FluxGuidance")
    assert g["inputs"]["guidance"] == 2.6
    assert any(n["class_type"] == "AIGeneratedWatermark" for n in wf.values())
    assert next(n for n in wf.values() if n["class_type"] == "KSampler")["inputs"]["seed"] == it.seed
    assert step1.dataset_workflow(it, 3.0)
    for bad in (2.1, 3.1):
        with pytest.raises(ValueError):
            step1.dataset_workflow(it, bad)


def test_start_command_strict_sha256() -> None:
    b = step1.node_bundle()
    script = shlex.split(step1.start_command(b, model_revision=REV, model_sha256=SHA.upper()))[2]
    assert f'= "{SHA}"' in script and "MODELO_SHA256_NO_COINCIDE" in script
    assert script.index("curl -sSL") < script.index("sha256sum") < script.index("exec python main.py")
    assert "sha256sum" not in shlex.split(step1.start_command(b, model_revision=REV))[2]
    for bad in ("", "xyz", "b" * 63):
        with pytest.raises(ValueError):
            step1.start_command(b, model_revision=REV, model_sha256=bad)


def test_execute_preconditions_abort_before_any_pod(tmp_path: Path) -> None:
    items = step1.dataset_items(step1.parse_dataset_ids("v01-v02"))
    g = Gql()
    kw: dict[str, Any] = {"model_revision": REV}
    with pytest.raises(ValueError, match="FLUX_FP8_SHA256"):
        step1.execute(g.api(), "img", tmp_path / "o", dataset=items, **kw)
    with pytest.raises(ValueError, match="excluyentes"):
        step1.execute(g.api(), "img", tmp_path / "o", dataset=items, model_sha256=SHA,
                      variants=step1.default_variants(2), **kw)
    with pytest.raises(ValueError, match="approved"):
        step1.execute(g.api(), "img", tmp_path / "approved", dataset=items, model_sha256=SHA, **kw)
    nine = [step1.DatasetItem(f"v{i:02d}", "p", "c", i) for i in range(1, 10)]
    with pytest.raises(ValueError):
        step1.execute(g.api(), "img", tmp_path / "o", dataset=nine, model_sha256=SHA, **kw)
    assert g.queries == []  # nada llegó a RunPod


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
    calls: ClassVar[list[tuple[dict[str, Any], Any]]] = []
    on_run: ClassVar[Any] = None

    def __init__(self, *a: Any, **k: Any) -> None:
        self._client = _FakeClient()

    def run_workflow(self, wf: dict[str, Any], job: Any) -> tuple[None, list[bytes]]:
        _FakeBackend.calls.append((wf, job))  # el Gate real corre dentro de run_workflow
        if _FakeBackend.on_run:
            _FakeBackend.on_run()
        return None, [_png()]


def _patch_pod(monkeypatch: pytest.MonkeyPatch) -> None:
    _FakeBackend.calls = []
    _FakeBackend.on_run = None
    monkeypatch.setattr(step1, "_wait_comfy", lambda *a, **k: None)
    monkeypatch.setattr(step1.httpx, "Client", _FakeClient)
    monkeypatch.setattr(step1, "RunPodPodBackend", _FakeBackend)


def test_execute_batch_one_pod_pending_private_with_captions_and_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    g = Gql()
    api = g.api()  # el cliente GraphQL (mock) se crea ANTES de sustituir httpx.Client
    _patch_pod(monkeypatch)
    items = step1.dataset_items(step1.parse_dataset_ids("v01-v03"))
    out = tmp_path / "o"
    rep = step1.execute(api, "img", out, model_revision=REV, watermarker=_marker, dataset=items,
                        model_sha256=SHA)
    assert rep["terminated"] and not rep["errors"] and rep["images"] == 3
    assert [c[1].prompt for c in _FakeBackend.calls] == [it.prompt for it in items]  # Gate por prompt
    assert all(c[1].content_rating == "sfw" for c in _FakeBackend.calls)
    assert sum("deployPod" in q or "podFindAndDeployOnDemand" in q for q in g.queries) == 1  # un pod
    pend = out / "pending"
    assert sorted(p.name for p in pend.glob("*.png")) == ["v01.png", "v02.png", "v03.png"]
    for it in items:
        assert (pend / f"{it.id}.txt").read_text("utf-8").strip() == it.caption
    assert not any(".raw" in p.name for p in pend.iterdir()) and not (out / "approved").exists()
    idx = json.loads((pend / "dataset.json").read_text("utf-8"))
    assert idx["status"] == "pending" and idx["model_sha256"] == SHA and idx["model_revision"] == REV
    assert [i["id"] for i in idx["images"]] == ["v01", "v02", "v03"]
    assert all(len(i["sha256"]) == 64 and i["guidance"] == 2.6 and i["prompt"] for i in idx["images"])
    assert idx["stopped_by_cap"] == [] and len(rep["dataset"]) == 3 and rep["variants"] is None


def test_execute_ref_ids_in_one_pod_with_captions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    g = Gql()
    api = g.api()
    _patch_pod(monkeypatch)
    items = step1.dataset_items(step1.parse_dataset_ids("ref_front,ref_back"))
    out = tmp_path / "o"
    rep = step1.execute(api, "img", out, model_revision=REV, watermarker=_marker, dataset=items,
                        model_sha256=SHA)
    assert rep["terminated"] and not rep["errors"] and rep["images"] == 2
    pend = out / "pending"
    assert sorted(p.name for p in pend.glob("*.png")) == ["ref_back.png", "ref_front.png"]
    assert (pend / "ref_front.txt").read_text("utf-8").strip() == items[0].caption
    idx = json.loads((pend / "dataset.json").read_text("utf-8"))
    assert [i["id"] for i in idx["images"]] == ["ref_front", "ref_back"]
    assert [c[1].prompt for c in _FakeBackend.calls] == [i.prompt for i in items]  # Gate por variación
    assert sum("deployPod" in q or "podFindAndDeployOnDemand" in q for q in g.queries) == 1


def test_unknown_id_in_cli_fails_before_any_pod(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    made: list[str] = []
    env = {"RUNPOD_API_KEY": "k", "HF_MODEL_REVISION": REV, "FLUX_FP8_SHA256": SHA}
    argv = ["--image", "x", "--out", str(tmp_path), "--dataset", "ref_front,ref_side", "--execute",
            "--owner-approved"]
    def factory(key: str) -> Any:
        made.append(key)
        return object()

    assert step1.main(argv, env, factory) == 2
    assert made == [] and "ref_side" in capsys.readouterr().err
    ok = ["--image", "x", "--out", str(tmp_path), "--dataset", "ref_front,ref_back"]
    assert step1.main(ok, env) == 0  # simulacro con mock, sin red


def test_unmarked_image_aborts_batch_without_leftovers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    g = Gql()
    api = g.api()
    _patch_pod(monkeypatch)
    items = step1.dataset_items(step1.parse_dataset_ids("v01-v03"))
    out = tmp_path / "o"
    rep = step1.execute(api, "img", out, model_revision=REV, watermarker=_no_marker, dataset=items,
                        model_sha256=SHA)
    assert g.terminated and rep["terminated"] and rep["errors"]
    pend = out / "pending"
    assert not list(pend.glob("*.png")) and not list(pend.glob("*.txt"))
    assert not (pend / "dataset.json").exists() and len(_FakeBackend.calls) == 1


def test_stops_and_returns_generated_when_cap_is_near(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    g = Gql()
    api = g.api()
    _patch_pod(monkeypatch)
    clock = {"t": 1000.0}
    monkeypatch.setattr(step1, "time", SimpleNamespace(monotonic=lambda: clock["t"], sleep=lambda s: None))
    _FakeBackend.on_run = lambda: clock.__setitem__("t", clock["t"] + 10_000.0)
    items = step1.dataset_items(step1.parse_dataset_ids("v01-v04"))
    out = tmp_path / "o"
    rep = step1.execute(api, "img", out, model_revision=REV, watermarker=_marker, dataset=items,
                        model_sha256=SHA)
    assert rep["terminated"] and not rep["errors"] and rep["images"] == 1
    assert rep["stopped_by_cap"] == ["v02", "v03", "v04"] and len(_FakeBackend.calls) == 1
    idx = json.loads((out / "pending" / "dataset.json").read_text("utf-8"))
    assert [i["id"] for i in idx["images"]] == ["v01"] and idx["stopped_by_cap"] == ["v02", "v03", "v04"]


def test_cli_dataset(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = ["--image", "x", "--out", str(tmp_path / "o")]
    env = {"RUNPOD_API_KEY": "k", "HF_MODEL_REVISION": REV}
    assert step1.main([*out, "--dataset", "v01-v02"], env) == 0  # simulacro con mock, sin red
    rep = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert rep["mock"] is True and rep["dataset"] == ["v01", "v02"]
    assert step1.main([*out, "--dataset", "v01-v09"], env) == 2  # más de 8 por pod
    assert step1.main([*out, "--dataset", "v01", "--guidance", "3.5"], env) == 2
    base = [*out, "--dataset", "v01-v08", "--execute"]
    assert step1.main(base, env) == 2  # sin --owner-approved
    assert step1.main([*base, "--owner-approved"], env) == 2  # sin FLUX_FP8_SHA256
    assert "FLUX_FP8_SHA256" in capsys.readouterr().err
    assert step1.main([*base, "--cap-usd", "1.51", "--owner-approved", "--model-sha256", SHA], env) == 2


def test_cli_passes_sha_and_guidance_to_execute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    def fake_execute(api: object, image: str, out: Path, **kw: Any) -> dict[str, object]:
        seen.update(kw)
        return {"terminated": True, "errors": []}

    monkeypatch.setattr(step1, "execute", fake_execute)
    argv = ["--image", "x", "--out", str(tmp_path), "--dataset", "v01-v08", "--execute",
            "--owner-approved", "--guidance", "2.8"]
    env = {"RUNPOD_API_KEY": "k", "HF_MODEL_REVISION": REV, "FLUX_FP8_SHA256": SHA}
    assert step1.main(argv, env, lambda k: object()) == 0  # type: ignore[arg-type,return-value]
    assert seen["model_sha256"] == SHA and seen["guidance"] == 2.8 and seen["cap_usd"] == 0.5
    assert [i.id for i in seen["dataset"]] == [f"v{n:02d}" for n in range(1, 9)]
    assert seen["variants"] is None
