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
_AGE_RE = re.compile(
    r"\b(\d{1,2})\s*(?:yo|y/o|yrs?|years?|anos?)\b"
    r"|\b(?:age|aged|edad)\s*(\d{1,2})\b"
)


class BlocklistError(RuntimeError):
    """Blocklist ausente o inválida: el Gate bloquea todo (fail-closed)."""


def _fold(text: str) -> str:
    t = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in t if not unicodedata.combining(c))


def _words(text: str) -> str:
    """Texto sin acentos ni puntuación, con leetspeak simple normalizado."""
    t = _fold(text).translate(_LEET)
    return " ".join(re.sub(r"[^a-z0-9/]+", " ", t).split())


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
            patterns.append(re.compile(r"\b" + r" ".join(re.escape(w) for w in words) + r"\b"))
    if not patterns:
        raise BlocklistError("blocklist sin términos válidos")
    stated = max(int(data.get("min_stated_age", MIN_AGE_FLOOR)), MIN_AGE_FLOOR)
    return tuple(patterns), stated


def find_violations(text: str, path: Path = BLOCKLIST_PATH) -> list[str]:
    """Razones de bloqueo encontradas en `text` (lista vacía = limpio)."""
    patterns, min_age = _load(str(path))
    words = _words(text)
    reasons = [f"término bloqueado: {p.pattern}" for p in patterns if p.search(words)]
    for m in _AGE_RE.finditer(_ages(text)):
        age = int(m.group(1) or m.group(2))
        if age < min_age:
            reasons.append(f"edad declarada {age} < {min_age}")
    return reasons
