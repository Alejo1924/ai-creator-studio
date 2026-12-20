/* Panel de aprobación. Contrato: docs/contracts/04-api-panel.md (MH-123).
     GET  /api/assets?review_status=pending -> {items:[Asset], next_cursor}
     GET  /api/assets/{id}                  -> Asset con preview_url prefirmada (<=300 s)
     POST /api/assets/{id}/approve|reject   {notes} -> Asset (409 watermark_missing, destination_not_sfw,
                                            already_reviewed; reject sin notas -> 422 notes_required)
   Este archivo solo habla con la API real: los datos de ejemplo viven en apps/panel/dev/ (fuera de lo servido). */
(function () {
  "use strict";
  var L = window.PanelLogic;

  var $ = function (id) { return document.getElementById(id); };
  var state = { items: [], sel: null };

  // Errores del contrato: {"error": {"code", "message"}}; 401 = sesión caducada.
  function failure(r) {
    if (r.status === 401) { window.location.href = "/"; }
    return r.json().catch(function () { return {}; }).then(function (b) {
      var e = (b && b.error) || {};
      throw new Error((e.code ? e.code + ": " : "") + (e.message || "HTTP " + r.status));
    });
  }

  function load() {
    return fetch("/api/assets?review_status=pending").then(function (r) {
      return r.ok ? r.json() : failure(r);
    }).then(function (page) { return page.items; }); // TODO: paginar con next_cursor
  }

  // preview_url es prefirmada y de corta vida: no se cachea, se pide al seleccionar.
  function fetchDetail(asset) {
    return fetch("/api/assets/" + encodeURIComponent(asset.id)).then(function (r) {
      return r.ok ? r.json() : failure(r);
    });
  }

  // El revisor lo pone el servidor desde la sesión; nunca se envía en el body.
  function send(asset, decision, notes) {
    return fetch("/api/assets/" + encodeURIComponent(asset.id) + "/" + decision, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ notes: notes })
    }).then(function (r) { return r.ok ? r.json() : failure(r); });
  }

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text; // siempre textContent: nada de HTML inyectado
    return e;
  }

  function renderList() {
    var ul = $("pending");
    ul.textContent = "";
    var pend = state.items.filter(function (a) { return a.review_status === "pending"; });
    $("count").textContent = String(pend.length);
    $("empty").hidden = pend.length > 0;
    pend.forEach(function (a) {
      var li = el("li");
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", String(state.sel === a.id));
      var b = el("button", "item" + (state.sel === a.id ? " is-sel" : ""));
      b.type = "button";
      b.appendChild(el("span", "id", a.id));
      b.appendChild(el("span", "tag", a.kind + " · " + a.content_rating));
      if (a.watermark_applied !== true) b.appendChild(el("span", "tag warn", "sin marca de agua"));
      b.addEventListener("click", function () { select(a.id); });
      li.appendChild(b);
      ul.appendChild(li);
    });
  }

  function current() {
    return state.items.filter(function (a) { return a.id === state.sel; })[0] || null;
  }

  function select(id) {
    state.sel = id;
    $("adult-check").checked = false;
    $("notes").value = "";
    $("status").textContent = "";
    renderList();
    renderDetail();
    var asset = current();
    fetchDetail(asset).then(function (fresh) {
      if (state.sel !== id) return;
      state.items = state.items.map(function (x) { return x.id === id ? fresh : x; });
      renderDetail();
    }).catch(function (e) { $("status").textContent = "Error: " + e.message; });
  }

  function renderDetail() {
    var a = current();
    $("no-sel").hidden = !!a;
    $("detail").hidden = !a;
    if (!a) return;
    var p = $("preview");
    p.textContent = "";
    if (a.width && a.height) p.style.aspectRatio = a.width + " / " + a.height; // reserva espacio, CLS 0
    if (a.preview_url) {
      var m = a.kind === "video" ? el("video") : el("img");
      if (a.kind === "video") m.controls = true; else m.alt = "Vista previa del asset " + a.id;
      m.src = a.preview_url;
      p.appendChild(m);
    } else {
      p.appendChild(el("span", "muted", "Sin vista previa"));
    }
    var dl = $("meta");
    dl.textContent = "";
    [["Asset", a.id], ["Tipo", a.kind], ["Clasificación", a.content_rating],
     ["Marca de agua", a.watermark_applied === true ? "sí" : "NO"], ["Prompt", a.prompt], ["Seed", a.seed],
     ["Modelo", a.model], ["LoRA", a.lora], ["Backend", a.backend]].forEach(function (kv) {
      dl.appendChild(el("dt", null, kv[0]));
      dl.appendChild(el("dd", null, kv[1] == null ? "—" : String(kv[1])));
    });
    refresh();
  }

  function refresh() {
    var a = current();
    if (!a) return;
    var blockers = L.approveBlockers(a, $("adult-check").checked);
    $("approve").disabled = blockers.length > 0;
    var box = $("blockers");
    box.textContent = "";
    box.hidden = blockers.length === 0;
    blockers.forEach(function (t) { box.appendChild(el("p", null, t)); });
  }

  function decide(decision) {
    var a = current();
    if (!a) return;
    var notes = $("notes").value;
    var bl = decision === "approve" ? L.approveBlockers(a, $("adult-check").checked) : L.rejectBlockers(a, notes);
    if (bl.length) { $("status").textContent = bl[0]; return; }
    $("approve").disabled = true; $("reject").disabled = true;
    $("detail").setAttribute("aria-busy", "true");
    send(a, decision, notes.trim()).then(function (res) {
      a.review_status = res.review_status;
      state.sel = null;
      renderList(); renderDetail();
      $("no-sel").textContent = "Asset " + a.id + ": " + res.review_status + ". Selecciona otro.";
    }).catch(function (e) {
      $("status").textContent = "Error: " + e.message; // el servidor puede rechazar (p. ej. sin watermark)
      refresh();
    }).then(function () {
      $("reject").disabled = false;
      $("detail").removeAttribute("aria-busy");
    });
  }

  $("adult-check").addEventListener("change", refresh);
  $("approve").addEventListener("click", function () { decide("approve"); });
  $("reject").addEventListener("click", function () { decide("reject"); });

  load().then(function (items) { state.items = items; renderList(); })
    .catch(function (e) { $("status").textContent = "No se pudo cargar: " + e.message; });
})();
