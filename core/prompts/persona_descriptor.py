"""Constantes del descriptor fijo de Ariana, leídas de persona_descriptor.yaml (fuente única)."""
from __future__ import annotations

from pathlib import Path

import yaml

_DATA = yaml.safe_load((Path(__file__).with_name("persona_descriptor.yaml")).read_text("utf-8"))
TRIGGER: str = " ".join(str(_DATA["trigger"]).split())
DESCRIPTOR: str = " ".join(str(_DATA["descriptor"]).split())
FULL_DESCRIPTOR: str = f"{TRIGGER}, {DESCRIPTOR}"
