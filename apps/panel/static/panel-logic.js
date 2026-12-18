/* Lógica pura de la revisión (sin DOM). El servidor es quien manda: esto es
   solo la capa de UI y NO sustituye la validación del backend (SPEC §7.3, §7.4). */
(function (root) {
  "use strict";
  // Destinos públicos que exigen content_rating = sfw (SPEC §7.6).
  // Valores de Asset.intended_use (contrato 04-api-panel): internal no es público.
  var PUBLIC_TARGETS = ["profile_photo", "banner", "fanvue_intro", "instagram", "tiktok"];

  // Devuelve la lista de motivos por los que NO se puede aprobar. Vacía = habilitado.
  function approveBlockers(asset, adultConfirmed) {
    var out = [];
    if (!asset || asset.review_status !== "pending") out.push("El asset no está pendiente.");
    if (!asset || asset.watermark_applied !== true) {
      out.push("Sin marca de agua «AI generated» (watermark_applied=true): no se puede aprobar.");
    }
    if (asset && asset.content_rating !== "sfw" && asset.content_rating !== "adult") {
      out.push("Clasificación desconocida.");
    }
    // Aviso informativo; la barrera real es el 409 destination_not_sfw del servidor.
    if (asset && asset.content_rating === "adult" && PUBLIC_TARGETS.indexOf(asset.intended_use) !== -1) {
      out.push("Un asset adult no puede ir a perfil público, Instagram o TikTok.");
    }
    if (!adultConfirmed) out.push("Falta confirmar que el personaje se ve claramente adulto.");
    return out;
  }

  function rejectBlockers(asset, notes) {
    var out = [];
    if (!asset || asset.review_status !== "pending") out.push("El asset no está pendiente.");
    if (!notes || !notes.trim()) out.push("Escribe una nota para rechazar.");
    return out;
  }

  var api = { approveBlockers: approveBlockers, rejectBlockers: rejectBlockers, PUBLIC_TARGETS: PUBLIC_TARGETS };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.PanelLogic = api;
})(typeof window !== "undefined" ? window : globalThis);
