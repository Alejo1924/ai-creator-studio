# Cumplimiento (Compliance)

## Compliance Gate (`core/compliance`)

- `evaluate_job` devuelve `queued` o `blocked`; falla cerrado (blocklist ilegible, rating desconocido, edad ausente).
- **`negative_prompt` no se evalúa** contra la blocklist: suele contener esos términos para excluirlos.
- Si el job trae `workflow`, se inspeccionan sus nodos contra `forbidden_nodes` de `blocklist.yaml` (face swap / copia de rostros de terceros). El flag `uses_face_swap` solo suma bloqueos; no puede desbloquear.
- El worker debe volver a llamar al Gate antes de ejecutar, y la base de datos debe reforzarlo con constraint/trigger.

Pendiente de ampliar. Los requisitos no negociables están en la sección 7 de [`SPEC.md`](../SPEC.md) y los de la mensajería con fans (Fase 2) en la sección 13.3.
