"""API FastAPI (contrato docs/contracts/04, MH-123).
Ejecutar: uvicorn --factory apps.api.main:create_app

Autenticación: el revisor sale de la sesión del panel, nunca del body. Mientras
studio-frontend/devops no aporten la sesión, `auth` por defecto responde 401
(fallo cerrado: nadie puede aprobar ni rechazar sin identidad).
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Iterator
from typing import Any, Literal
from uuid import UUID

import psycopg
import redis
from fastapi import APIRouter, Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import AliasChoices, BaseModel, Field, model_validator

from apps.common import db
from apps.common.gate import GateFn, load_gate
from apps.common.jobqueue import JobQueue
from apps.common.ports import InMemoryStorage, Storage
from apps.common.service import create_job
from core.storage import make_storage

log = logging.getLogger("api")

Rating = Literal["sfw", "adult"]
Use = Literal["internal", "fanvue_profile", "fanvue_banner", "fanvue_intro", "instagram", "tiktok"]
AuthFn = Callable[[Request], str]


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str = ""):
        self.status, self.code, self.message = status, code, message or code


def _no_session_auth(request: Request) -> str:
    raise ApiError(401, "unauthenticated", "sesión del panel requerida")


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


class JobIn(BaseModel):
    persona_id: str
    type: Literal["image", "video", "sequence"] = "image"
    content_rating: Rating = "sfw"
    intended_use: Use = Field(default="internal", validation_alias=AliasChoices("intended_use", "destination"))
    prompt: str = Field(min_length=1)
    negative_prompt: str = ""
    seed: int
    workflow_name: str
    model: str | None = None
    priority: int = Field(default=5, ge=0, le=9)
    source_asset_id: UUID | None = None  # I2V: id de un asset approved de la BD (no un archivo)

    @model_validator(mode="after")
    def _public_use_is_sfw(self) -> JobIn:  # sec. 7.6
        if self.intended_use != "internal" and self.content_rating != "sfw":
            raise ValueError("perfil público, Fanvue intro, Instagram y TikTok exigen sfw")
        return self


class ReviewIn(BaseModel):
    notes: str | None = None  # el revisor NO viene en el body


ASSET_SELECT = (
    "SELECT a.id, a.job_id, a.kind, a.r2_key, a.width, a.height, a.duration_s,"
    " a.watermark_applied, a.review_status, a.reviewer, a.reviewed_at, a.notes, a.created_at,"
    " j.content_rating, j.intended_use, j.prompt, j.seed, j.model, j.lora, b.name AS backend"
    " FROM assets a JOIN jobs j ON j.id = a.job_id LEFT JOIN backends b ON b.id = j.backend_id"
)


def _page(rows: list[dict[str, Any]], limit: int) -> tuple[list[dict[str, Any]], str | None]:
    if len(rows) > limit:
        rows = rows[:limit]
        last = rows[-1]
        return rows, f"{last['created_at'].isoformat()}|{last['id']}"
    return rows, None


def _cursor(cursor: str | None) -> tuple[str, str] | None:
    if not cursor:
        return None
    ts, _, rid = cursor.partition("|")
    if not rid:
        raise ApiError(422, "invalid_cursor")
    return ts, rid


def create_app(
    *,
    gate: GateFn | None = None,
    queue: JobQueue | None = None,
    storage: Storage | None = None,
    db_url: str | None = None,
    auth: AuthFn | None = None,
) -> FastAPI:
    app = FastAPI(title="AI Creator Studio API")
    gate_fn = gate or load_gate()
    q = queue or JobQueue(redis.Redis.from_url(os.environ["REDIS_URL"]))
    if storage is None:
        storage = make_storage()
        if isinstance(storage, InMemoryStorage):
            log.warning("Usando almacenamiento mock (R2 sin configurar)")
    store: Storage = storage
    auth_fn: AuthFn = auth or _no_session_auth

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse({"error": {"code": exc.code, "message": exc.message}}, exc.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        msg = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        return JSONResponse({"error": {"code": "validation_error", "message": msg}}, 422)

    def get_conn() -> Iterator[psycopg.Connection[dict[str, Any]]]:
        conn = db.connect(db_url)
        try:
            yield conn
        finally:
            conn.close()

    def user(request: Request) -> str:
        return auth_fn(request)

    Conn = Depends(get_conn)
    User = Depends(user)

    def asset_out(row: dict[str, Any]) -> dict[str, Any]:
        out = {k: v for k, v in row.items() if k != "intended_use"}
        key = row["r2_key"]
        out["preview_url"] = store.presigned_get(key, 300) if store.exists(key) else None
        return out

    open_router = APIRouter(prefix="/api")
    router = APIRouter(prefix="/api", dependencies=[User])

    @open_router.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @router.post("/personas", status_code=201)
    def add_persona(body: PersonaIn, conn: Any = Conn) -> dict[str, Any]:
        row = conn.execute(
            "INSERT INTO personas (name, lora_trigger, lora_path, apparent_age_min, description)"
            " VALUES (%s,%s,%s,%s,%s) RETURNING *",
            (body.name, body.lora_trigger, body.lora_path, body.apparent_age_min, body.description),
        ).fetchone()
        conn.commit()
        return row  # type: ignore[no-any-return]

    @router.post("/backends", status_code=201)
    def add_backend(body: BackendIn, conn: Any = Conn, who: str = User) -> dict[str, Any]:
        if body.adult_allowed and any(
            "runpod" in v.casefold() for v in (body.type, body.name, body.endpoint)
        ):
            raise ApiError(422, "compliance", "RunPod se registra siempre con adult_allowed=false")
        try:
            row = conn.execute(
                "INSERT INTO backends (name, type, endpoint, adult_allowed, active)"
                " VALUES (%s,%s,%s,%s,%s) RETURNING *",
                (body.name, body.type, body.endpoint, body.adult_allowed, body.active),
            ).fetchone()
            db.audit(conn, "backend", row["id"], "backend_registered", who,
                     {"adult_allowed": body.adult_allowed, "type": body.type})
            conn.commit()
        except psycopg.errors.IntegrityError as exc:
            conn.rollback()
            raise ApiError(409, "backend_conflict", str(exc).splitlines()[0]) from exc
        return row  # type: ignore[no-any-return]

    @router.get("/backends")
    def list_backends(conn: Any = Conn) -> list[dict[str, Any]]:
        return conn.execute("SELECT * FROM backends ORDER BY name").fetchall()  # type: ignore[no-any-return]

    @router.post("/jobs", status_code=201)
    def add_job(body: JobIn, conn: Any = Conn, who: str = User) -> dict[str, Any]:
        try:
            return create_job(conn, q, gate_fn, body.model_dump(), actor=who)
        except LookupError as exc:
            raise ApiError(404, "not_found", str(exc)) from exc

    @router.get("/jobs/{job_id}")
    def get_job(job_id: str, conn: Any = Conn) -> dict[str, Any]:
        try:
            row = conn.execute("SELECT * FROM jobs WHERE id=%s", (job_id,)).fetchone()
        except psycopg.errors.InvalidTextRepresentation:
            row = None
        if row is None:
            raise ApiError(404, "not_found")
        assets = conn.execute(ASSET_SELECT + " WHERE a.job_id=%s ORDER BY a.created_at, a.id",
                              (job_id,)).fetchall()
        return {**row, "assets": [asset_out(a) for a in assets]}

    @router.get("/jobs")
    def list_jobs(
        status: Literal["queued", "running", "done", "failed", "blocked"] | None = None,
        limit: int = Query(50, ge=1, le=200),
        cursor: str | None = None,
        conn: Any = Conn,
    ) -> dict[str, Any]:
        sql = "SELECT * FROM jobs WHERE true"
        args: list[Any] = []
        if status:
            sql += " AND status=%s"
            args.append(status)
        cur = _cursor(cursor)
        if cur:
            sql += " AND (created_at, id) > (%s::timestamptz, %s::uuid)"
            args += list(cur)
        rows = conn.execute(sql + " ORDER BY created_at, id LIMIT %s", [*args, limit + 1]).fetchall()
        items, nxt = _page(rows, limit)
        return {"items": items, "next_cursor": nxt}

    @router.get("/assets")
    def list_assets(
        review_status: Literal["pending", "approved", "rejected"] = "pending",
        limit: int = Query(50, ge=1, le=200),
        cursor: str | None = None,
        conn: Any = Conn,
    ) -> dict[str, Any]:
        sql = ASSET_SELECT + " WHERE a.review_status=%s"
        args: list[Any] = [review_status]
        cur = _cursor(cursor)
        if cur:
            sql += " AND (a.created_at, a.id) > (%s::timestamptz, %s::uuid)"
            args += list(cur)
        rows = conn.execute(sql + " ORDER BY a.created_at, a.id LIMIT %s", [*args, limit + 1]).fetchall()
        items, nxt = _page(rows, limit)
        return {"items": [asset_out(r) for r in items], "next_cursor": nxt}

    @router.get("/assets/{asset_id}")
    def get_asset(asset_id: str, conn: Any = Conn) -> dict[str, Any]:
        return asset_out(_load_asset(conn, asset_id))

    def _load_asset(conn: Any, asset_id: str, lock: bool = False) -> dict[str, Any]:
        try:
            row = conn.execute(
                ASSET_SELECT + " WHERE a.id=%s" + (" FOR UPDATE OF a" if lock else ""), (asset_id,)
            ).fetchone()
        except psycopg.errors.InvalidTextRepresentation:
            conn.rollback()
            row = None
        if row is None:
            raise ApiError(404, "not_found")
        return row  # type: ignore[no-any-return]

    def _review(asset_id: str, notes: str | None, new_status: str, who: str, conn: Any) -> dict[str, Any]:
        asset = _load_asset(conn, asset_id, lock=True)
        if asset["review_status"] != "pending":
            raise ApiError(409, "already_reviewed")
        if new_status == "approved":
            if not asset["watermark_applied"]:
                raise ApiError(409, "watermark_missing", "el asset no tiene marca de IA")
            if asset["intended_use"] != "internal" and asset["content_rating"] != "sfw":
                raise ApiError(409, "destination_not_sfw")
        old_key = asset["r2_key"]
        new_key = f"{new_status}/{old_key.split('/', 1)[1]}"
        try:
            conn.execute(
                "UPDATE assets SET review_status=%s, r2_key=%s, reviewer=%s, notes=%s WHERE id=%s",
                (new_status, new_key, who, notes, asset_id),
            )
            store.move(old_key, new_key)
            try:
                conn.commit()  # el trigger de la BD escribe audit_log con la trazabilidad
            except Exception:
                store.move(new_key, old_key)  # compensación: BD y R2 no divergen
                raise
        except psycopg.errors.RaiseException as exc:  # defensa de la BD
            conn.rollback()
            code = "watermark_missing" if "watermark" in str(exc) else "review_rejected"
            raise ApiError(409, code, str(exc).splitlines()[0]) from exc
        except Exception:
            conn.rollback()
            raise
        return asset_out(_load_asset(conn, asset_id))

    @router.post("/assets/{asset_id}/approve")
    def approve(asset_id: str, body: ReviewIn | None = None, conn: Any = Conn, who: str = User) -> dict[str, Any]:
        return _review(asset_id, body.notes if body else None, "approved", who, conn)

    @router.post("/assets/{asset_id}/reject")
    def reject(asset_id: str, body: ReviewIn | None = None, conn: Any = Conn, who: str = User) -> dict[str, Any]:
        if body is None or not (body.notes or "").strip():
            raise ApiError(422, "notes_required", "reject exige notas")
        return _review(asset_id, body.notes, "rejected", who, conn)

    app.include_router(open_router)
    app.include_router(router)
    return app
