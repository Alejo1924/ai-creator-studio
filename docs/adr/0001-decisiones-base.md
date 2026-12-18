# ADR 0001 — Decisiones base

Estado: aceptado.

1. **Cola: Redis** (zset con prioridad y reintentos propios, ya implementada en MH-118 tras una interfaz `Queue`); no se migra a `rq`. Enmienda 2026-12-18: se acepta lo implementado para no rehacer trabajo.
2. **BD: psycopg3 + migraciones SQL versionadas** en `db/migrations` (con triggers de §7: audit_log solo inserción, watermark, enrutamiento adult); no se migra a SQLAlchemy/Alembic. Tests con Postgres 16 y Redis 7 temporales.
3. **Async HTTP: `httpx`**; el worker `rq` ejecuta código síncrono que envuelve `asyncio.run` o usa `httpx.Client` (decisión del backend, mismo contrato).
4. **Compliance en capas:** el Gate se llama en API, en worker y en el repositorio de assets; más constraints/triggers en Postgres. Sin flags de entorno que lo desactiven.
5. **Workflows por nombre** desde `workflows/*.json`; el watermark está dentro del workflow y `core/media` aplica el respaldo.
6. **Proveedores externos con mocks** (RunPod, R2, Telegram, Fanvue) detrás de Protocols; la implementación real se activa solo con credenciales cargadas por el dueño en el servidor.
7. **Python 3.12, ruff, mypy, pytest**; requirements.txt y requirements-dev.txt en la raíz.
8. **Un módulo, un dueño** (SPEC §9); `core/compliance` y `tests/compliance` solo con revisión de studio-compliance y studio-arquitectura.
