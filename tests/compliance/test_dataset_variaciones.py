"""MH-295: las 24 variaciones SFW del dataset pasan la blocklist, llevan el descriptor adulto y
la silueta vigente, y el descriptor es IDÉNTICO en todas las copias del repo."""
import re
from pathlib import Path

import yaml

from core.compliance.blocklist import find_violations

ROOT = Path(__file__).resolve().parents[2]
YAML = ROOT / "core" / "prompts" / "ariana_images.yaml"
SILUETA = (
    "curvy athletic build, strong and muscular but fuller, very large, full, rounded bust, "
    "pronounced hourglass figure, very narrow waist, toned abdomen, wide hips, "
    "full, firm rounded glutes from training, athletic toned legs, firm defined thighs"
)
# Un escalón, no más: sin intensificadores de tamaño.
INTENSIFICADORES = re.compile(r"huge|extreme|massive|enormous|giant|gigantic|exaggerat|oversized bust|implant",
                              re.IGNORECASE)
# Nada que induzca a mirar el busto o los glúteos (encuadre, énfasis, escote).
ENFOQUE = re.compile(
    r"cleavage|bust focus|chest close-?up|focus on (?:her |the )?(?:bust|chest|glutes|butt)|"
    r"close-?up of (?:her |the )?(?:bust|chest|glutes)|from below|low angle|low-angle|arched back",
    re.IGNORECASE,
)
VIEJOS = ("medium bust", "slim build", "medium rounded hips", "larger bust", "medium hips", "defined waist",
          "athletic fitness build", "visible muscle tone")
# Ropa que NO debe aparecer: escotes, transparencias, lencería, bikini.
PROHIBIDA = re.compile(
    r"cleavage|plunging|low[- ]cut|low neckline|see-through|sheer|lingerie|bikini|swimsuit|crop top|bodysuit",
    re.IGNORECASE,
)


# Lista blanca ESTRICTA (excepción (b) del dueño): SOLO esta frase y SOLO en estos dos ids.
FRASE_ENTERIZO = "athletic one-piece, full coverage"
IDS_ENTERIZO = frozenset({"ref_onepiece_front", "ref_onepiece_back"})
ENTERIZO = re.compile(r"one[- ]?piece|swimwear", re.IGNORECASE)


def ropa_prohibida(texto: str, vid: str) -> list[str]:
    """Términos de ropa vetados que quedan tras aplicar la lista blanca (vacío = limpio)."""
    t = " ".join(texto.split())
    if vid in IDS_ENTERIZO:
        t = t.replace(FRASE_ENTERIZO, "")
    return [m.group(0) for r in (PROHIBIDA, ENTERIZO) for m in r.finditer(t)]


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


def test_son_24_variaciones_mas_4_referencias_unicas() -> None:
    vs = _vs()
    assert len(vs) == 24
    assert {v["id"] for v in _todas()} - {v["id"] for v in vs} == {
        "ref_front", "ref_back", "ref_onepiece_front", "ref_onepiece_back",
        "ref_dress_front", "ref_dress_side", "ref_dress_three_quarter"}
    assert len({v["id"] for v in _todas()}) == 31
    assert len({v["prompt"] for v in _todas()}) == 31


ENCUADRE = ("camera at eye level", "framed so her full body fills almost the whole vertical frame",
            "soft side light", "plain solid", "arms relaxed at her sides", "9:16")
REFS_DE_CUERPO = ("ref_front", "ref_back", "ref_onepiece_front", "ref_onepiece_back",
                  "ref_dress_front", "ref_dress_side", "ref_dress_three_quarter")


def test_encuadre_cuerpo_entero_lleno_luz_lateral_y_fondo_liso_en_todas_las_refs() -> None:
    por_id = {v["id"]: v for v in _todas()}
    for vid in REFS_DE_CUERPO:
        for campo in ("prompt", "caption"):
            texto = _norm(por_id[vid][campo])
            if campo == "caption":
                texto = texto + ", 9:16"  # el caption no lleva formato; el prompt sí
            for parte in ENCUADRE:
                assert parte in texto, (vid, campo, parte)
            assert "light gray background" not in texto and "even daylight" not in texto
            for malo in ("body volume", "skin-tight", "cling"):  # solo el negativo puede nombrarlos
                assert malo not in texto, (vid, campo, malo)
        assert por_id[vid]["shot"] == "full body"


def test_vestido_entallado_opaco_no_tenso_sin_escote_ni_cortes() -> None:
    por_id = {v["id"]: v for v in _todas()}
    vistas = {"ref_dress_front": "frontal angle", "ref_dress_side": "side view in profile",
              "ref_dress_three_quarter": "three-quarter angle"}
    for vid, vista in vistas.items():
        v = por_id[vid]
        assert v["content_rating"] == "sfw" and v["intended_use"] == "internal"
        for campo in ("prompt", "caption"):
            t = _norm(v[campo])
            assert vista in t
            assert ("a fitted knit dress in a thick, structured fabric that skims the body with a little ease, "
                    "opaque matte deep burgundy, knee-length, high crew neckline, long sleeves") in t, (vid, campo)
            # Redacción positiva: ni «skin-tight» ni «cling» ni «body volume» en el positivo/caption.
            for malo in ("skin-tight", "cling", "body volume", "tight"):
                assert malo not in t, (vid, campo, malo)
            assert "contrasts with the dress" in t and "standing straight" in t
            assert "one-piece" not in t
            for malo in ("slit", "cut-out", "sheer", "plunging", "low neckline", "over her shoulder",
                         "arch", "close-up", "low angle", "from below"):
                assert malo not in t, (vid, campo, malo)
    neg = _norm(_cfg()["dataset"]["negative"])
    for malo in ("skin-tight", "clingy fabric", "slit", "cut-outs", "plunging neckline", "see-through fabric"):
        assert malo in neg


def test_lista_blanca_enterizo_solo_frase_exacta_y_solo_en_esos_ids() -> None:
    cfg = _cfg()
    pol = cfg["dataset"]["one_piece_policy"]
    assert set(pol["ids"]) == IDS_ENTERIZO and pol["phrase"] == FRASE_ENTERIZO
    assert pol["content_rating"] == "sfw" and pol["intended_use"] == "internal"
    assert pol["output"] == "pending_only" and pol["public_use"] is False
    assert 2 <= pol["max_in_lora_dataset"] <= 4
    por_id = {v["id"]: v for v in _todas()}
    for vid, v in por_id.items():
        for campo in ("prompt", "caption"):
            texto = _norm(v[campo])
            if vid in IDS_ENTERIZO:
                assert FRASE_ENTERIZO in texto and texto.count("one-piece") == 1, (vid, campo)
                assert v["content_rating"] == "sfw" and v["intended_use"] == "internal"
                assert "opaque" in texto and "high crew neckline" in texto
                assert "full body" in texto and "camera at eye level" in texto
                for malo in ("wet", "high-cut", "over her shoulder", "arch", "low angle", "close-up"):
                    assert malo not in texto, (vid, malo)
            else:
                assert "one-piece" not in texto, (vid, campo)  # fuera de la lista blanca: prohibido


def test_referencia_del_dueno_solo_texto_sin_imagen_de_entrada() -> None:
    """La foto de referencia (persona real) solo se traduce a texto: nada de LoadImage/IP-Adapter/img2img."""
    entrada = re.compile(r"loadimage|ip[- ]?adapter|img2img|image[- ]to[- ]image|reference photo",
                         re.IGNORECASE)
    for ruta in (YAML, ROOT / "core/prompts/lifestyle.yaml"):
        datos = yaml.safe_load(ruta.read_text(encoding="utf-8"))  # sin comentarios
        assert not entrada.search(str(datos)), ruta.name
    for v in _todas():
        assert not entrada.search(v["prompt"] + v["caption"]), v["id"]
    desc = _norm(_cfg()["descriptor"])
    for parte in ("curvy athletic build, strong and muscular but fuller", "very large, full, rounded bust",
                  "pronounced hourglass figure", "very narrow waist", "wide hips", "toned abdomen",
                  "full, firm rounded glutes from training", "athletic toned legs", "firm defined thighs"):
        assert parte in desc, parte
    assert "adult woman in her late twenties" in desc and find_violations(desc) == []


def test_ningun_prompt_induce_a_mirar_busto_o_gluteos() -> None:
    cfg = _cfg()
    for v in _todas():
        for campo in ("prompt", "caption"):
            assert not ENFOQUE.search(v[campo]), (v["id"], campo)
    for texto in (cfg["descriptor"], cfg["style"], *[t["positive"] for t in cfg["templates"].values()]):
        assert not ENFOQUE.search(" ".join(str(texto).split()))
    # El negativo SÍ nombra lo vetado (no lo pide, lo excluye).
    assert "plunging neckline" in cfg["dataset"]["negative"]
    descriptor = _norm(cfg["descriptor"])
    assert "very large, full, rounded bust, pronounced hourglass figure, very narrow waist" in descriptor
    assert "adult woman in her late twenties" in descriptor
    assert not INTENSIFICADORES.search(descriptor)
    for v in _todas():
        assert not INTENSIFICADORES.search(v["prompt"] + " " + v["caption"]), v["id"]


def test_cuatro_referencias_con_camara_neutra() -> None:
    por_id = {v["id"]: v for v in _todas()}
    for vid in ("ref_front", "ref_back", "ref_onepiece_front", "ref_onepiece_back"):
        p = por_id[vid]["prompt"]
        assert "camera at eye level" in p and "arms relaxed at her sides" in p and "full body" in p
        for malo in ("close-up", "low angle", "arch", "over her shoulder"):
            assert malo not in p, (vid, malo)


def test_lista_blanca_no_relaja_otros_terminos() -> None:
    ok = f"wearing an opaque {FRASE_ENTERIZO}"
    assert ropa_prohibida(ok, "ref_onepiece_front") == []
    assert ropa_prohibida(ok, "ref_front") != []  # la frase sigue vetada fuera de sus ids
    assert ropa_prohibida(ok, "v01") != []
    for malo in ("bikini", "swimsuit", "swimwear", "bodysuit", "lingerie", "see-through", "cleavage", "low-cut"):
        for vid in (*IDS_ENTERIZO, "v01"):
            assert ropa_prohibida(f"{ok}, {malo}", vid) != [], (vid, malo)
    assert ropa_prohibida("athletic one-piece", "ref_onepiece_back") != []  # sin «full coverage»
    assert ropa_prohibida("athletic one-piece, full coverage, one-piece", "ref_onepiece_back") != []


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


MIN_TRES_CUARTOS = 14  # ángulo de tres cuartos predominante (hay 16 de 24)
TELA = "in a thick, structured fabric that skims the body with a little ease"


def test_dataset_definitivo_cobertura_tres_cuartos_y_pocos_retratos() -> None:
    vs = _vs()
    assert [v["id"] for v in vs] == [f"v{n:02d}" for n in range(1, 25)]  # ids estables
    assert {v["shot"] for v in vs} == {"portrait", "full body"}
    assert {v["angle"] for v in vs} == {"frontal", "three-quarter", "profile", "back"}
    assert {v["light"] for v in vs} == {"window", "golden hour", "warm interior", "overcast"}
    retratos = [v for v in vs if v["shot"] == "portrait"]
    assert len(retratos) <= _cfg()["dataset"]["max_portraits"] <= 2
    tres_cuartos = [v for v in vs if v["angle"] == "three-quarter"]
    assert len(tres_cuartos) >= MIN_TRES_CUARTOS and len(tres_cuartos) > len(vs) / 2
    for angulo in ("frontal", "profile", "back"):
        assert any(v["angle"] == angulo for v in vs)


def test_dataset_definitivo_encuadre_luz_lateral_y_ropa_cerrada() -> None:
    for v in _vs():
        for campo in ("prompt", "caption"):
            t = _norm(v[campo])
            assert "camera at eye level" in t and "side light" in t, (v["id"], campo)
            assert TELA in t, (v["id"], campo)  # ropa gruesa, opaca y mate que «skims the body»
            assert "opaque" in t or "matte" in t, (v["id"], campo)
            if v["shot"] == "full body":
                assert "framed so her full body fills almost the whole vertical frame" in t, v["id"]
            for malo in ("skin-tight", "cling", "body volume", "tight", "slit", "cut-out", "sheer",
                         "plunging", "low neckline", "over her shoulder", "arch", "close-up", "from below"):
                assert malo not in t, (v["id"], campo, malo)
        assert "background slightly soft" in v["prompt"] and "9:16" in v["prompt"]


def test_dataset_definitivo_cupo_de_vestido_y_enterizo() -> None:
    """Cupo ≤ 4 de vestido + enterizo entre las 24. Las ref_* (5) son pruebas aparte, no dataset."""
    cfg = _cfg()
    cupo = cfg["dataset"]["max_dress_or_onepiece_in_v"]
    assert cupo <= 4
    con_vestido = [v["id"] for v in _vs() if re.search(r"\bdress\b|one-piece", v["prompt"])]
    assert len(con_vestido) <= cupo
    assert not [v["id"] for v in _vs() if "one-piece" in v["prompt"] or "one-piece" in v["caption"]]
    assert len(con_vestido) == 2 and set(con_vestido) == {"v03", "v19"}
    refs = [v["id"] for v in _todas() if v["id"].startswith(("ref_dress_", "ref_onepiece_"))]
    assert len(refs) == 5  # intactas; las usa solo la prueba interna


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
            assert ropa_prohibida(texto, v["id"]) == [], (v["id"], campo)
            assert not any(x in texto for x in VIEJOS), (v["id"], campo)
        assert "9:16" in v["prompt"], v["id"]
        assert "fitted" in v["prompt"] or "tailored" in v["prompt"], v["id"]
        for prohibido in ("film grain", "shallow depth of field", "pers0na_ai"):
            assert prohibido not in v["prompt"] and prohibido not in v["caption"], v["id"]
    assert find_violations(cfg["dataset"]["negative"]) == []


def test_referencias_ref_intactas_en_el_dataset_definitivo() -> None:
    """Las 7 ref_* (incl. la aprobada ref_dress_three_quarter y la lista blanca) no se tocan."""
    por_id = {v["id"]: v for v in _todas()}
    assert set(por_id) - {v["id"] for v in _vs()} == set(REFS_DE_CUERPO)
    aprobada = por_id["ref_dress_three_quarter"]["prompt"]
    assert "fitted knit dress in a thick, structured fabric that skims the body with a little ease" in aprobada
    assert "opaque matte deep burgundy, knee-length, high crew neckline, long sleeves" in aprobada
    for vid in IDS_ENTERIZO:
        assert FRASE_ENTERIZO in por_id[vid]["prompt"]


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
    plano = " ".join(persona_md.split())
    assert SILUETA in plano
    assert "medium bust" not in persona_md.replace("«busto medio»", "")
