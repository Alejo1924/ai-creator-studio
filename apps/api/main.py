"""API FastAPI. Ejecutar: uvicorn --factory apps.api.main:create_app

TODO(MH-123 / studio-frontend): autenticación del panel (PANEL_ADMIN_USER / hash).
Hasta entonces el revisor es un campo obligatorio y queda en audit_log.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from typing import Any, Literal

import psycopg
import redis
from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, Field, field_validator, model_validator

from apps.common import db
from apps.common.gate import GateFn, load_gate
from apps.common.jobqueue import JobQueue
from apps.common.ports import InMemoryStorage, Storage
from apps.common.service import create_job

log = logging.getLogger("api")

Rating = Literal["sfw", "adult"]
Use = Literal["internal", "profile_photo", "banner", "fanvue_intro", "instagram", "tiktok"]


class PersonaIn(BaseModel):
    name: str
    lora_trigger: str
    lora_path: str | None = None
    apparent_age_min: int = Field(ge=25)  # sec. 7.1
    description: str = ""


class BackendIn(BaseModel):
    name: str
    type: Literal["runpod_pod", "runpod_serverless", "local", "other"]
    endpoint: str
    adult_allowed: bool = False
    active: bool = True

    @field_validator("adult_allowed")
    @classmethod
    def _no_adult_runpod(cls, v: bool, info: Any) -> bool:
        if v and str(info.data.get("type", "")).startswith("runpod"):
            raise ValueError("los backends de RunPod se registran siempre con adult_allowed=false")
        return v


class JobIn(BaseModel):
    persona_id: str
    type: Literal["image", "video", "sequence"] = "image"
    content_rating: Rating = "sfw"
    intended_use: Use = "internal"
    prompt: str = Field(min_length=1)
    negative_prompt: str = ""
    seed: int
    workflow_name: str
    model: str | None = None
    priority: int = Field(default=5, ge=0, le=9)

    @model_validator(mode="after")
    def _public_use_is_sfw(self) -> JobIn:  # sec. 7.6
        if self.intended_use != "internal" and self.content_rating != "sfw":
            raise ValueError("perfil público, Fanvue intro, Instagram y TikTok exigen sfw")
        return self


class ReviewIn(BaseModel):
    reviewer: str = Field(min_length=1)
    notes: str | None = None

    @field_validator("reviewer")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("reviewer obligatorio")
        return v.strip()


def create_app(
    *,
    gate: GateFn | None = None,
    queue: JobQueue | None = None,
    storage: Storage | None = None,
    db_url: str | None = None,
) -> FastAPI:
    app = FastAPI(title="AI Creator Studio API")
    gate_fn = gate or load_gate()
    q = queue or JobQueue(redis.Redis.from_url(os.environ["REDIS_URL"]))
    if storage is None:
        log.warning("Usando almacenamiento mock (R2 sin configurar)")
        storage = InMemoryStorage()
    store: Storage = storage

    def get_conn() -> Iterator[psycopg.Connection[dict[str, Any]]]:
        conn = db.connect(db_url)
        try:
            yield conn
        finally:
            conn.close()

    Conn = Depends(get_conn)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/personas", status_code=201)
    def add_persona(body: PersonaIn, conn: Any = Conn) -> dict[str, Any]:
        row = conn.execute(
            "INSERT INTO personas (name, lora_trigger, lora_path, apparent_age_min, description)"
            " VALUES (%s,%s,%s,%s,%s) RETURNING *",
            (body.name, body.lora_trigger, body.lora_path, body.apparent_age_min, body.description),
        ).fetchone()
        conn.commit()
        return row  # type: ignore[no-any-return]

    @app.post("/backends", status_code=201)
    def add_backend(body: BackendIn, conn: Any = Conn) -> dict[str, Any]:
        try:
            row = conn.execute(
                "INSERT INTO backends (name, type, endpoint, adult_allowed, active)"
                " VALUES (%s,%s,%s,%s,%s) RETURNING *",
                (body.name, body.type, body.endpoint, body.adult_allowed, body.active),
            ).fetchone()
            db.audit(conn, "backend", row["id"], "backend_registered", "api",
                     {"adult_allowed": body.adult_allowed, "type": body.type})
            conn.commit()
        except psycopg.errors.IntegrityError as exc:
            conn.rollback()
            raise HTTPException(409, str(exc).splitlines()[0]) from exc
        return row  # type: ignore[no-any-return]

    @app.get("/backends")
    def list_backends(conn: Any = Conn) -> list[dict[str, Any]]:
        return conn.execute("SELECT * FROM backends ORDER BY name").fetchall()  # type: ignore[no-any-return]

    @app.post("/jobs", status_code=201)
    def add_job(body: JobIn, conn: Any = Conn) -> dict[str, Any]:
        try:
            return create_job(conn, q, gate_fn, body.model_dump())
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.get("/jobs/{job_id}")
    def get_job(job_id: str, conn: Any = Conn) -> dict[str, Any]:
        row = conn.execute("SELECT * FROM jobs WHERE id=%s", (job_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "job no existe")
        return row  # type: ignore[no-any-return]

    @app.get("/assets")
    def list_assets(
        review_status: Literal["pending", "approved", "rejected"] = Query("pending"),
        conn: Any = Conn,
    ) -> list[dict[str, Any]]:
        return conn.execute(  # type: ignore[no-any-return]
            "SELECT a.*, j.content_rating, j.prompt, j.seed FROM assets a JOIN jobs j ON j.id=a.job_id"
            " WHERE a.review_status=%s ORDER BY a.id",
            (review_status,),
        ).fetchall()

    def _review(asset_id: str, body: ReviewIn, new_status: str, conn: Any) -> dict[str, Any]:
        asset = conn.execute("SELECT * FROM assets WHERE id=%s FOR UPDATE", (asset_id,)).fetchone()
        if asset is None:
            raise HTTPException(404, "asset no existe")
        if asset["review_status"] != "pending":
            raise HTTPException(409, "asset ya revisado")
        old_key = asset["r2_key"]
        new_key = f"{new_status}/{old_key.split('/', 1)[1]}"
        try:
            row = conn.execute(
                "UPDATE assets SET review_status=%s, r2_key=%s, reviewer=%s, notes=%s"
                " WHERE id=%s RETURNING *",
                (new_status, new_key, body.reviewer, body.notes, asset_id),
            ).fetchone()
            store.move(old_key, new_key)
            conn.commit()  # el trigger de la BD escribe audit_log con la trazabilidad
        except psycopg.errors.RaiseException as exc:  # p. ej. sin watermark_applied
            conn.rollback()
            raise HTTPException(409, str(exc).splitlines()[0]) from exc
        except Exception:
            conn.rollback()
            raise
        return row  # type: ignore[no-any-return]

    @app.post("/assets/{asset_id}/approve")
    def approve(asset_id: str, body: ReviewIn, conn: Any = Conn) -> dict[str, Any]:
        return _review(asset_id, body, "approved", conn)

    @app.post("/assets/{asset_id}/reject")
    def reject(asset_id: str, body: ReviewIn, conn: Any = Conn) -> dict[str, Any]:
        return _review(asset_id, body, "rejected", conn)

    return app
