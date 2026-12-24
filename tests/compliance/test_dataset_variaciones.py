"""MH-295: las 24 variaciones SFW del dataset pasan la blocklist, llevan el descriptor adulto y
la silueta vigente, y el descriptor es IDÉNTICO en todas las copias del repo."""
import re
from pathlib import Path

import yaml

from core.compliance.blocklist import find_violations

ROOT = Path(__file__).resolve().parents[2]
YAML = ROOT / "core" / "prompts" / "ariana_images.yaml"
SILUETA = "athletic fitness build with visible muscle tone, full bust, defined waist, wide hips"
VIEJOS = ("medium bust", "slim build", "medium rounded hips", "larger bust", "hourglass", "medium hips")
# Ropa que NO debe aparecer: escotes, transparencias, lencería, bikini.
PROHIBIDA = re.compile(
    r"cleavage|plunging|low[- ]cut|low neckline|see-through|sheer|lingerie|bikini|swimsuit|crop top|bodysuit",
    re.IGNORECASE,
)


def _cfg() -> dict:  # type: ignore[type-arg]
    return yaml.safe_load(YAML.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _norm(s: str) -> str:
    return " ".join(str(s).split())


def _sin_trigger(s: str) -> str:
    return _norm(s).removeprefix("pers0na_ai, ")


def _todas() -> list[dict]:  # type: ignore[type-arg]
    return _cfg()["dataset"]["variations"]  # type: ignore[no-any-return]


def _vs() -> list[dict]:  # type: ignore[type-arg]
    return [v for v in _todas() if re.fullmatch(r"v\d\d", v["id"])]


def test_son_24_variaciones_mas_2_referencias_unicas() -> None:
    vs = _vs()
    assert len(vs) == 24
    assert {v["id"] for v in _todas()} - {v["id"] for v in vs} == {"ref_front", "ref_back"}
    assert len({v["id"] for v in _todas()}) == 26
    assert len({v["prompt"] for v in _todas()}) == 26


def test_referencias_fitness_neutras_y_opacas() -> None:
    by_id = {v["id"]: v for v in _todas()}
    for vid, vista in (("ref_front", "frontal angle"), ("ref_back", "back view")):
        v = by_id[vid]
        p = v["prompt"]
        assert v["shot"] == "full body" and vista in p and "9:16" in p
        assert "arms relaxed at her sides" in p and "camera at eye level" in p
        assert "opaque fitted high-neck sports top and full-length leggings" in p
        for malo in ("over her shoulder", "arch", "low angle", "close-up", "bikini", "swimsuit", "film grain",
                     "shallow depth of field"):
            assert malo not in p and malo not in v["caption"], (vid, malo)


def test_cobertura_y_mas_medio_cuerpo_y_cuerpo_entero() -> None:
    vs = _vs()
    assert {v["shot"] for v in vs} == {"portrait", "medium shot", "full body"}
    assert {v["angle"] for v in vs} == {"frontal", "three-quarter", "profile"}
    assert {v["light"] for v in vs} == {"window", "golden hour", "warm interior", "overcast"}
    retratos = [v for v in vs if v["shot"] == "portrait"]
    assert len(retratos) <= 4 and len(vs) - len(retratos) >= 20


def test_variaciones_pasan_blocklist_descriptor_adulto_y_silueta() -> None:
    cfg = _cfg()
    assert cfg["dataset"]["apparent_age_min"] >= 25
    descriptor = _norm(cfg["descriptor"])
    for v in _todas():
        for campo in ("prompt", "caption"):
            texto = _norm(v[campo])
            assert descriptor in texto, (v["id"], campo)
            assert SILUETA in texto, (v["id"], campo)
            assert find_violations(texto) == [], (v["id"], campo)
            assert not PROHIBIDA.search(texto), (v["id"], campo)
            assert not any(x in texto for x in VIEJOS), (v["id"], campo)
        assert "9:16" in v["prompt"], v["id"]
        assert "fitted" in v["prompt"] or "tailored" in v["prompt"], v["id"]
        for prohibido in ("film grain", "shallow depth of field", "pers0na_ai"):
            assert prohibido not in v["prompt"] and prohibido not in v["caption"], v["id"]
    assert find_violations(cfg["dataset"]["negative"]) == []


def test_prueba_prioritaria_v13_v17_v21() -> None:
    by_id = {v["id"]: v for v in _todas()}
    assert by_id["v13"]["shot"] == "medium shot" and "midi dress" in by_id["v13"]["prompt"]
    assert by_id["v17"]["shot"] == "full body" and "linen dress" in by_id["v17"]["prompt"]
    assert by_id["v21"]["shot"] == "full body" and "trousers" in by_id["v21"]["prompt"]


def test_descriptor_identico_en_todas_las_copias() -> None:
    """Una sola silueta/descriptor: ariana_images, lifestyle, lora_plan y dataset_plan coinciden."""
    base = _norm(_cfg()["descriptor"])
    life = yaml.safe_load((ROOT / "core/prompts/lifestyle.yaml").read_text(encoding="utf-8"))
    lora = yaml.safe_load((ROOT / "training/lora_plan.yaml").read_text(encoding="utf-8"))
    plan = yaml.safe_load((ROOT / "training/dataset_plan.yaml").read_text(encoding="utf-8"))
    assert _sin_trigger(life["fixed_descriptor"]) == base
    assert _sin_trigger(lora["persona"]["fixed_descriptor"]) == base
    assert _sin_trigger(plan["identity"]["fixed_descriptor"]) == base
    assert SILUETA in base and "adult woman in her late twenties" in base
    assert find_violations(base) == []
    persona_md = (ROOT / "training/persona.md").read_text(encoding="utf-8")
    assert SILUETA.replace(", full bust, defined waist, wide hips", "") in persona_md
    assert "full bust, defined waist, wide hips" in persona_md and "hourglass" not in persona_md
    assert "medium bust" not in persona_md.replace("«busto medio»", "")
