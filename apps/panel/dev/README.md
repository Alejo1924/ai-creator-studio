# Panel en modo demo local (MH-215)

Solo para capturas. Servidor de la biblioteca estándar de Python (sin instalar nada), escucha únicamente en
`127.0.0.1`, sin autenticación real (revisor fijo `demo`) y con datos en memoria (`demo_assets.json`, 6
pendientes: con y sin `watermark_applied`, y un adult con uso público que el servidor bloquea).

```powershell
python apps/panel/dev/demo_server.py `
  --port 8765
```

Abrir `http://127.0.0.1:8765/`. Reglas que se mantienen: aprobar queda deshabilitado sin
`watermark_applied=true` (la UI y el servidor demo devuelven `409 watermark_missing`), adult con uso público →
`409 destination_not_sfw`, rechazar exige notas. No hay opción para saltarlas. Reiniciar el proceso restaura los datos.

`ejemplo.html` es una página aparte que solo muestra el resultado de `PanelLogic` sobre assets de ejemplo.
