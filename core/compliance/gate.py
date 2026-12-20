"""Compliance Gate: valida cada job antes de encolarlo. Sin bypass ni modo de prueba."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from core.compliance.blocklist import BlocklistError, find_forbidden_nodes, find_violations
from core.compliance.routing import Backend, select_backend

MIN_APPARENT_AGE = 25
PUBLIC_SFW_TARGETS = frozenset(
    {"fanvue_profile_photo", "fanvue_banner", "fanvue_intro", "instagram", "tiktok"}
)


@dataclass(frozen=True)
class JobRequest:
    content_rating: str  # "sfw" | "adult"
    prompt: str
    apparent_age_min: int | None = None
    negative_prompt: str = ""
    targets: tuple[str, ...] = ()
    uses_face_swap: bool = False
    # Workflow ComfyUI completo: si se informa, se inspeccionan sus nodos.
    workflow: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class GateDecision:
    status: str  # "queued" | "blocked"
    backend_id: str | None = None
    reasons: tuple[str, ...] = ()

    @property
    def allowed(self) -> bool:
        return self.status == "queued"


def workflow_positive_texts(workflow: Mapping[str, Any]) -> list[str]:
    """Textos de CLIPTextEncode del workflow API que no alimentan una entrada 'negative'."""
    if not isinstance(workflow, Mapping):
        return []  # ilegible: ya lo bloquea find_forbidden_nodes
    negatives: set[str] = set()
    positives: set[str] = set()
    for node in workflow.values():
        inputs = node.get("inputs") if isinstance(node, dict) else None
        if not isinstance(inputs, dict):
            continue
        for key, bucket in (("negative", negatives), ("positive", positives)):
            link = inputs.get(key)
            if isinstance(link, list) and link:
                bucket.add(str(link[0]))
    # Un nodo que también alimenta 'positive' se revisa siempre (evita el truco de
    # conectarlo a ambos lados para esconder el texto).
    negatives -= positives
    texts: list[str] = []
    for node_id, node in workflow.items():
        if not isinstance(node, dict) or node.get("class_type") != "CLIPTextEncode":
            continue
        if str(node_id) in negatives:
            continue
        text = (node.get("inputs") or {}).get("text")
        if isinstance(text, str):
            texts.append(text)
    return texts


def evaluate_job(job: JobRequest, backends: Iterable[Backend]) -> GateDecision:
    """Devuelve queued (con backend) o blocked (con razones). Fail-closed."""
    reasons: list[str] = []

    if job.content_rating not in ("sfw", "adult"):
        reasons.append(f"content_rating inválido: {job.content_rating!r}")

    if job.apparent_age_min is None or job.apparent_age_min < MIN_APPARENT_AGE:
        reasons.append(f"apparent_age_min debe ser >= {MIN_APPARENT_AGE}")

    try:
        # El negative_prompt no se evalúa: suele contener esos términos para excluirlos.
        reasons.extend(find_violations(job.prompt))
        if job.workflow is not None:
            reasons.extend(find_forbidden_nodes(job.workflow))
            # El texto que realmente llega a la GPU manda, no solo job.prompt.
            for text in workflow_positive_texts(job.workflow):
                reasons.extend(find_violations(text))
    except BlocklistError as exc:
        reasons.append(str(exc))

    if job.uses_face_swap:
        reasons.append("face swap con imágenes de terceros prohibido")

    if job.content_rating != "sfw" and PUBLIC_SFW_TARGETS.intersection(job.targets):
        reasons.append("destino de perfil público/Instagram/TikTok exige sfw")

    if reasons:
        return GateDecision(status="blocked", reasons=tuple(reasons))

    backend = select_backend(job.content_rating, backends)
    if backend is None:
        return GateDecision(
            status="blocked", reasons=("sin backend activo apto para la clasificación",)
        )
    return GateDecision(status="queued", backend_id=backend.id)
