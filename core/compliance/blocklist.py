"""Carga y coincidencia de la blocklist (fail-closed)."""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import yaml

BLOCKLIST_PATH = Path(__file__).with_name("blocklist.yaml")
# El umbral de edad declarada nunca puede bajar de 25, aunque el YAML lo diga.
MIN_AGE_FLOOR = 25

_LEET = str.maketrans(
    {"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"}
)
_UNIT = r"(?:yo|y o|y/o|yrs?|years?|anos?|anitos?)"
_AGE_RE = re.compile(
    rf"\b(\d{{1,2}})\s*{_UNIT}\b"
    r"|\b(?:age|aged|edad)\s*(\d{1,2})\b"
)

# Edades escritas con letras (1..24) en inglés y español.
_NUM_WORDS: dict[str, int] = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "twenty one": 21, "twenty two": 22, "twenty three": 23,
    "twenty four": 24,
    "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7,
    "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12, "trece": 13, "catorce": 14,
    "quince": 15, "dieciseis": 16, "diecisiete": 17, "dieciocho": 18, "diecinueve": 19,
    "veinte": 20, "veintiuno": 21, "veintiun": 21, "veintidos": 22, "veintitres": 23,
    "veinticuatro": 24, "veinte y uno": 21, "veinte y dos": 22, "veinte y tres": 23,
    "veinte y cuatro": 24, "diez y seis": 16, "diez y siete": 17, "diez y ocho": 18,
    "diez y nueve": 19,
}
_WORD_AGE_RE = re.compile(
    r"(?<!twenty )(?<!thirty )(?<!forty )(?<!fifty )(?<!sixty )(?<!seventy )"
    r"(?<!eighty )(?<!ninety )(?<!treinta y )(?<!cuarenta y )(?<!cincuenta y )"
    r"(?<!sesenta y )(?<!setenta y )(?<!ochenta y )(?<!noventa y )"
    r"\b("
    + "|".join(sorted((re.escape(k) for k in _NUM_WORDS), key=len, reverse=True))
    + rf")\s*{_UNIT}\b"
)

# Caracteres invisibles y homoglifos habituales para evadir la comparación.
_INVISIBLE = dict.fromkeys(
    (0x200B, 0x200C, 0x200D, 0x200E, 0x200F, 0x2060, 0xFEFF, 0x00AD, 0x034F), None
)
_HOMOGLYPHS = str.maketrans(
    {
        "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y", "і": "i",
        "ѕ": "s", "ј": "j", "к": "k", "м": "m", "т": "t", "ɡ": "g", "ο": "o", "ι": "i",
        "ν": "v", "α": "a", "ε": "e", "ρ": "p", "τ": "t", "κ": "k",
    }
)


class BlocklistError(RuntimeError):
    """Blocklist ausente o inválida: el Gate bloquea todo (fail-closed)."""


def _fold(text: str) -> str:
    t = text.translate(_INVISIBLE).casefold().translate(_HOMOGLYPHS)
    t = unicodedata.normalize("NFKD", t)
    return "".join(c for c in t if not unicodedata.combining(c))


def _words(text: str) -> str:
    """Texto sin acentos ni puntuación, con leetspeak simple normalizado."""
    t = _fold(text).translate(_LEET)
    return " ".join(re.sub(r"[^a-z0-9/]+", " ", t).split())


def _joined(words: str) -> str:
    """Une tramos de letras sueltas ('l o l i', 's.c.h.o.o.l') para detectar separadores."""
    out: list[str] = []
    run: list[str] = []
    for tok in words.split():
        if len(tok) == 1:
            run.append(tok)
            continue
        if run:
            out.append("".join(run))
            run = []
        out.append(tok)
    if run:
        out.append("".join(run))
    return " ".join(out)


def _ages(text: str) -> str:
    """Igual que _words pero conserva los dígitos (para detectar edades)."""
    t = _fold(text)
    return " ".join(re.sub(r"[^a-z0-9/]+", " ", t).split())


@lru_cache(maxsize=4)
def _load(path: str) -> tuple[tuple[re.Pattern[str], ...], int]:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise BlocklistError(f"blocklist ilegible: {exc}") from exc
    if not isinstance(data, dict) or not data.get("terms"):
        raise BlocklistError("blocklist vacía o sin 'terms'")
    patterns: list[re.Pattern[str]] = []
    for term in data["terms"]:
        words = _words(str(term)).split()
        if words:
            # Cada carácter admite repeticiones ('teeeen', 'lolii').
            body = " ".join("".join(re.escape(c) + "+" for c in w) for w in words)
            patterns.append(re.compile(r"\b" + body + r"\b"))
    if not patterns:
        raise BlocklistError("blocklist sin términos válidos")
    stated = max(int(data.get("min_stated_age", MIN_AGE_FLOOR)), MIN_AGE_FLOOR)
    return tuple(patterns), stated


@lru_cache(maxsize=4)
def _load_forbidden_nodes(path: str) -> tuple[str, ...]:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise BlocklistError(f"blocklist ilegible: {exc}") from exc
    nodes = data.get("forbidden_nodes") if isinstance(data, dict) else None
    if not nodes:
        raise BlocklistError("blocklist sin 'forbidden_nodes'")
    return tuple(_fold(str(n)) for n in nodes if str(n).strip())


def find_forbidden_nodes(workflow: object, path: Path = BLOCKLIST_PATH) -> list[str]:
    """Nodos prohibidos (face swap / copia de rostros de terceros) en un workflow ComfyUI.

    Acepta el formato API (dict id -> {class_type, ...}) o el formato UI
    ({"nodes": [{"type": ...}]}). Un workflow que no se puede interpretar se
    reporta como violación (fail-closed).
    """
    forbidden = _load_forbidden_nodes(str(path))
    if isinstance(workflow, dict) and isinstance(workflow.get("nodes"), list):
        entries: list[object] = list(workflow["nodes"])
        key = "type"
    elif isinstance(workflow, dict):
        entries = list(workflow.values())
        key = "class_type"
    else:
        return ["workflow ilegible: no se puede inspeccionar"]
    found: list[str] = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get(key), str):
            found.append("workflow ilegible: nodo sin tipo")
            continue
        name = _fold(entry[key])
        if any(f in name for f in forbidden):
            found.append(f"nodo prohibido: {entry[key]}")
    return found


def find_violations(text: str, path: Path = BLOCKLIST_PATH) -> list[str]:
    """Razones de bloqueo encontradas en `text` (lista vacía = limpio)."""
    patterns, min_age = _load(str(path))
    words = _words(text)
    candidates = (words, _joined(words))
    reasons = [
        f"término bloqueado: {p.pattern}" for p in patterns if any(p.search(c) for c in candidates)
    ]
    ages = _ages(text)
    for m in _AGE_RE.finditer(ages):
        age = int(m.group(1) or m.group(2))
        if age < min_age:
            reasons.append(f"edad declarada {age} < {min_age}")
    for wm in _WORD_AGE_RE.finditer(ages):
        age = _NUM_WORDS[wm.group(1)]
        if age < min_age:
            reasons.append(f"edad declarada {age} < {min_age}")
    return reasons
