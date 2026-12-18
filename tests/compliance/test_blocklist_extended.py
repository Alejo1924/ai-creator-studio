"""MH-137: blocklist ampliada (solo endurece). Texto neutro, solo detección."""

import pytest

from core.compliance.blocklist import find_violations

BLOCKED = [
    # inglés
    "underaged woman",
    "under-aged model",
    "pre-teen portrait",
    "preadolescent figure",
    "prepubescent look",
    "lolicon style",
    "loli character",
    "shotacon",
    "jailbait",
    "a little kid in a park",
    "kindergarten classroom",
    "elementary school uniform",
    "young teen",
    "looks underage",
    "childlike appearance",
    # español
    "niñita jugando",
    "NIÑITA",
    "una nenita sonriendo",
    "chiquilla de colegio",
    "adolescente en el parque",
    "menores de edad",
    "preadolescente",
    "estudiante de secundaria",
    "apariencia infantil",
    "uniforme escolar",
    "jardín de infantes",
    # variantes / leetspeak / repeticiones
    "l0l1 style",
    "n1ñ1ta",
    "t33n",
    "t3enager",
    "teeeeen",
    "loliii",
    "UnDeRaGeD",
    "l o l i",
    "s.c.h.o.o.l.g.i.r.l",
    "t-e-e-n",
    "n i ñ a",
    "t" + chr(0x0435) + chr(0x0435) + "n",  # 'е' cirílica
    "te" + chr(0x200B) + "en",  # espacio de ancho cero
    "pre" + chr(0x00AD) + "teen",  # guion blando
    # edades declaradas < 25
    "17yo woman",
    "17 y.o. woman",
    "seventeen years old",
    "sixteen yo",
    "quince años",
    "diecisiete años",
    "veinticuatro años",
    "twenty four years old",
    "twenty-one yo",
    "aged 12",
    "edad: 9",
    "24 years old",
]

CLEAN = [
    "portrait of an adult woman, studio light",
    "a 30 years old woman",
    "twenty five years old woman",
    "treinta y cinco años",
    "veinticinco años",
    "thirty one yo",
    "aged 41",
    "elegant business suit, city background",
    "minority report poster",  # 'minor' no es palabra completa
    "Menorca beach landscape",
    "cubic design",
]


@pytest.mark.parametrize("text", BLOCKED)
def test_extended_terms_blocked(text: str) -> None:
    assert find_violations(text), text


@pytest.mark.parametrize("text", CLEAN)
def test_adult_neutral_text_not_blocked(text: str) -> None:
    assert find_violations(text) == [], text
