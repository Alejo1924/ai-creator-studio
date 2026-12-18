"use strict";
const test = require("node:test");
const assert = require("node:assert");
const L = require("../../apps/panel/static/panel-logic.js");

const ok = { id: "x", review_status: "pending", watermark_applied: true, content_rating: "sfw" };

test("asset válido y confirmado se puede aprobar", () => {
  assert.deepStrictEqual(L.approveBlockers(ok, true), []);
});

test("sin watermark_applied=true nunca se aprueba (false, undefined, null, 'true')", () => {
  for (const v of [false, undefined, null, "true", 1]) {
    const r = L.approveBlockers({ ...ok, watermark_applied: v }, true);
    assert.ok(r.length > 0, String(v));
  }
});

test("sin confirmación de adulto no se aprueba", () => {
  assert.ok(L.approveBlockers(ok, false).length > 0);
});

test("solo pendientes se aprueban", () => {
  for (const s of ["approved", "rejected", undefined]) {
    assert.ok(L.approveBlockers({ ...ok, review_status: s }, true).length > 0);
  }
});

test("asset nulo bloquea", () => {
  assert.ok(L.approveBlockers(null, true).length > 0);
});

test("clasificación desconocida bloquea", () => {
  assert.ok(L.approveBlockers({ ...ok, content_rating: "x" }, true).length > 0);
});

test("adult con destino público bloquea; sfw no", () => {
  for (const d of L.PUBLIC_TARGETS) {
    assert.ok(L.approveBlockers({ ...ok, content_rating: "adult", intended_use: d }, true).length > 0, d);
    assert.deepStrictEqual(L.approveBlockers({ ...ok, intended_use: d }, true), []);
  }
});

test("rechazar exige nota no vacía", () => {
  assert.ok(L.rejectBlockers(ok, "").length > 0);
  assert.ok(L.rejectBlockers(ok, "   ").length > 0);
  assert.ok(L.rejectBlockers(ok, undefined).length > 0);
  assert.deepStrictEqual(L.rejectBlockers(ok, "parece menor"), []);
});

test("no se rechaza un asset ya revisado", () => {
  assert.ok(L.rejectBlockers({ ...ok, review_status: "approved" }, "n").length > 0);
});
