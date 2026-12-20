# Checklist de revisión de PR (SPEC §7)

- [ ] Sin bandera/modo/config/variable de entorno que salte un requisito de §7 (ni "solo pruebas").
- [ ] Persona `apparent_age_min >= 25`; blocklist aplicada a prompt y negative; sin cambios a `blocklist.yaml` sin revisión humana.
- [ ] Sin face swap ni nodos con imágenes de terceros; solo LoRA propio.
- [ ] Asset final con watermark (workflow + respaldo ffmpeg); `approved` imposible sin `watermark_applied=true`.
- [ ] Nada pasa a `approved/` ni se publica sin acción explícita de revisor autenticado; el revisor sale de la sesión.
- [ ] `adult` solo a backend `active and adult_allowed`; RunPod siempre `adult_allowed=false`.
- [ ] Perfil/banner/intro/IG/TikTok solo `sfw`.
- [ ] audit_log solo inserción; registra prompt, seed, modelo, LoRA, backend, revisor.
- [ ] R2 privado; solo URLs prefirmadas cortas; sin URL pública.
- [ ] Sin secretos ni `.env`; solo `.env.example` vacío; logs sin credenciales.
- [ ] Proveedores externos mockeados en tests; tests sin contenido explícito.
- [ ] Si toca `core/compliance` o `tests/compliance`: comentario "Revisión: OK" de studio-compliance y studio-arquitectura.
- [ ] Comandos documentados en PowerShell con backtick.
- [ ] Rutas/contratos respetan `docs/contracts/`.
