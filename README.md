# AI Creator Studio

Plataforma propia para **diseñar, generar, revisar y publicar contenido visual (imágenes y videos cortos) de un personaje virtual 100 % ficticio**, hecho con IA open-source. Todo el flujo es propio: cola de trabajos, plantillas de prompts, ComfyUI, almacenamiento privado en Cloudflare R2 y **revisión humana obligatoria** antes de publicar.

La especificación completa está en [`SPEC.md`](SPEC.md).

## Fases

- **Fase 1 – MVP (solo SFW):** lifestyle, moda y viajes. Pipeline completo de punta a punta sobre un pod de RunPod, LoRA propio del personaje y captación de audiencia en redes.
- **Fase 2 – Monetización y mensajería:** SFW y contenido 18+ etiquetado, enrutado por clasificación solo a backends con `adult_allowed = true`; agente conversacional para Fanvue con LLM autoalojado. Empieza solo cuando se cumplan los requisitos previos de la sección 13.1 del SPEC.

## Cumplimiento (no negociable)

Es parte del producto y ningún agente puede quitarlo, desactivarlo ni ofrecer un modo para saltarlo (sección 7 del SPEC):

1. Personaje ficticio y claramente adulto (`apparent_age_min >= 25`); el Compliance Gate bloquea todo lo que sugiera minoría de edad.
2. Prohibido usar rostros de personas reales; sin face swap con imágenes de terceros.
3. Etiqueta de IA obligatoria en cada asset (marca de agua "AI generated").
4. Revisión humana obligatoria: nada se publica ni pasa a `approved` sin un revisor en el panel.
5. Enrutamiento por clasificación: contenido `adult` solo a backends con `adult_allowed = true`.
6. Perfil público y redes sociales: solo `sfw`.
7. Trazabilidad completa en `audit_log`.
8. Almacenamiento privado: el contenido 18+ nunca se sirve públicamente.
9. Mensajería con fans (Fase 2): todas las reglas de la sección 13.3, con tests.

Detalle en [`docs/compliance.md`](docs/compliance.md). Los cambios en `core/compliance/` requieren revisión del dueño (ver `CODEOWNERS`).

## Estructura

`apps/` (api, worker, scheduler) · `core/` (prompts, compliance, backends, comfy, media, storage) · `workflows/` · `training/` · `infra/` · `db/migrations/` · `tests/` · `docs/`.

## Configuración

Los valores reales van en un archivo de variables local, fuera del repositorio. El archivo de ejemplo versionado lista solo los nombres, sin valores (sección 11 del SPEC): cópialo con otro nombre en tu máquina y complétalo ahí. Nunca subas credenciales.

## Comandos (PowerShell)

```powershell
# Clonar y entrar
git clone git@github.com:Alejo1924/ai-creator-studio.git
Set-Location ai-creator-studio

# Trabajar en una rama nueva
git switch -c feat/mi-cambio
```

El backtick es el continuador de línea de PowerShell:

```powershell
git commit `
  -m "feat: descripción corta"

docker compose up -d `
  --build `
  --remove-orphans
```
