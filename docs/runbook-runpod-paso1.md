# Runbook Paso 1: prueba de conexión con RunPod (MH-217 / MH-208)

Objetivo: comprobar la conexión por menos de **USD 0,50**: 1 pod RTX 4090 → ComfyUI → 1 imagen
SFW de Ariana (adulta, descriptor MH-208) por el Compliance Gate → bajarla → terminar el pod →
consultar el gasto real a RunPod. Lo ejecuta Coulson **solo con aprobación del dueño** (dada
para este Paso 1). RunPod siempre `adult_allowed=false`; solo SFW.

## Garantías del script (`python -m core.backends.step1`)
- Sin `--execute` es un simulacro con el mock: no toca la red.
- Con `--execute` exige `--owner-approved` y `RUNPOD_API_KEY` en el entorno del proceso. El
  script no lee archivos de variables ni imprime la clave; la carga el dueño en el servidor.
- Tope duro 0,50 USD (no configurable por encima): gasto estimado = `cost` (USD/h que informa
  RunPod) × tiempo desde la creación. Al llegar al tope el pod se **termina** (DELETE) y el
  informe sale con `capped=true`. El pod se termina siempre (éxito, error o tope); sin volumen.
- El prompt pasa por `enforce_gate` + validación de workflow (watermark «AI generated» incluido
  en `image_sfw_v1`) antes de cualquier POST a ComfyUI.
- La imagen bajada (`step1_out/step1_0.png`) es una prueba técnica: no es un asset aprobado.

## Antes de ejecutar (Coulson)
1. Confirmar con el dueño que el Paso 1 sigue aprobado y que el saldo cubre ≥ 1 h de la 4090
   (RunPod lo exige para desplegar; es saldo, no gasto).
2. Elegir la **imagen de contenedor con ComfyUI** y el modelo de `image_sfw_v1` ya disponible
   en ella: si hay que descargar FLUX, el tiempo (y el costo) sube y puede topar los 0,50.
   Mientras no esté confirmada una imagen que traiga el modelo, no ejecutar.
3. **API: solo GraphQL** (`https://api.runpod.io/graphql`, decisión del dueño; la clave va en la
   cabecera `Authorization`, nunca en la URL ni en logs). Cliente: `core/backends/runpod_graphql.py`
   (`podFindAndDeployOnDemand`, `pod`, `podTerminate`, `myself`). Sin verificar en la doc: los campos
   `costPerHr`/`desiredStatus` y `clientBalance`/`currentSpendPerHr`, y la cabecera Bearer. **Antes
   de gastar**, prueba de solo lectura (no crea nada):
   ```powershell
   python -m core.backends.step1 `
     --check-auth
   ```
   Debe dar `auth_ok: true` y el saldo. Aviso de RunPod: GraphQL se retira a inicios de 2027.
   El gasto real del Paso 1 = `balance_before` − `balance_after` del informe (contrastar con la consola).
4. Tarifa de referencia: 4090 Secure USD 0,89/h [verificada 2026-12-20]; ~0,50 USD ≈ 33 min.

## Ejecutar (PowerShell)
```powershell
# 1) Simulacro (mock, sin red)
python -m core.backends.step1 `
  --image "<imagen-comfyui>"

# 2) Real (RUNPOD_API_KEY ya cargada por el dueño en el entorno del servidor)
python -m core.backends.step1 `
  --image "<imagen-comfyui>" `
  --execute `
  --owner-approved
```
Salida: un JSON con `pod_id`, `images`, `terminated`, `capped`, `estimated_usd`, `seconds`,
`errors` y `provider_billing` (respuesta cruda de RunPod).

## Después
- **Siempre revisa la consola de RunPod** (Pods y Network Volumes), aunque el informe diga
  `terminated: true`. Si la creación falla o no devuelve `id` (`CREATE_WITHOUT_ID`), el script
  busca por nombre (`step1-conexion`) y termina los que coincidan (`orphans_terminated`), pero
  puede quedar uno que no lo haga: confírmalo a mano.
- Mientras RunPod no informe el costo por hora se asume USD 1,34/h (conservador; espera máx.
  120 s), por lo que `estimated_usd` nunca es 0 en un fallo.
- Si `terminated` es `false` o hay `TERMINATE_FAILED`: terminar el pod a mano **de inmediato**
  en la consola de RunPod y avisar al dueño.
- Comparar `estimated_usd` con el gasto real de `provider_billing` y con la consola; comentar
  ambos en MH-217/MH-208. Verificar que no queda ningún pod ni volumen cobrando.
- No subir `step1_out/` a R2 ni al panel: no es contenido para aprobar.
