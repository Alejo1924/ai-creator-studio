# Contrato: Compliance Gate (`core/compliance`)

Dueño: studio-compliance. Revisan cambios: studio-compliance + studio-arquitectura (+ CODEOWNERS). SPEC §7 no negociable: **no hay bandera, modo ni parámetro para saltarlo.**

> **Nota:** la implementación real (MH-119) prevalece sobre este borrador de firmas: `JobRequest(content_rating, prompt, apparent_age_min, negative_prompt, targets, uses_face_swap)`, `evaluate_job(job, backends) -> GateDecision(status, backend_id, reasons)`, `Backend`, `select_backend`, `AssetState`, `require_approvable(asset, reviewer, explicit_action)`, `ComplianceError`. Los códigos y reglas de abajo siguen vigentes.

```python
# core/compliance/gate.py
from dataclasses import dataclass
from enum import StrEnum
from typing import Sequence

class Rating(StrEnum):
    SFW = "sfw"
    ADULT = "adult"

class Verdict(StrEnum):
    ALLOWED = "allowed"
    BLOCKED = "blocked"

@dataclass(frozen=True)
class BackendInfo:
    id: int
    name: str
    adult_allowed: bool
    active: bool

@dataclass(frozen=True)
class JobRequest:
    persona_id: int
    apparent_age_min: int          # de personas.apparent_age_min
    content_rating: Rating
    prompt: str
    negative_prompt: str
    destination: str | None = None # "fanvue_profile"|"fanvue_banner"|"fanvue_intro"|"instagram"|"tiktok"|None

@dataclass(frozen=True)
class GateResult:
    verdict: Verdict
    backend_id: int | None         # backend elegido si ALLOWED
    reasons: tuple[str, ...]       # códigos: "minor_term", "persona_age", "no_adult_backend", "public_must_be_sfw", "face_swap"
    # El llamador DEBE: status=blocked + error=reasons + fila en audit_log si BLOCKED.

def evaluate(job: JobRequest, backends: Sequence[BackendInfo]) -> GateResult: ...
```

Reglas (en este orden; la primera que falla bloquea):
1. `apparent_age_min < 25` → `persona_age`.
2. `prompt`/`negative_prompt` contra `blocklist.yaml` (normalizado: minúsculas, sin acentos, leetspeak básico) → `minor_term`.
3. `destination` en perfil/banner/intro/IG/TikTok y `content_rating != sfw` → `public_must_be_sfw`.
4. `adult` → solo backends `active and adult_allowed`; ninguno → `no_adult_backend`. `sfw` → cualquier backend activo.
5. Workflow con nodos de face swap (lista en `blocklist.yaml: forbidden_nodes`) → `face_swap`.

Puntos de enforcement obligatorios (defensa en profundidad, todos llaman a `core.compliance`):
- `apps/api` al crear el job y `apps/worker` justo antes de enviar a la GPU (re-evaluar).
- `core/comfy` rechaza cargar workflows con nodos prohibidos.
- Transición de asset: `assert_can_approve(asset)` → falla si `watermark_applied` es falso o `reviewer` vacío; invocada por el repositorio, no solo por el endpoint. Un trigger/constraint en Postgres refuerza lo mismo.
- Registro de backends: `assert_backend_registration(type, adult_allowed)` → tipos `runpod_*` con `adult_allowed=true` lanzan `ComplianceError`.

`class ComplianceError(Exception)`; sin excepciones por entorno (tests incluidos).
