-- 0001_initial.sql  (MH-118)  Fase 1: tablas de la sección 6 del SPEC.
-- Migración SOLO aditiva. No se aplica desde aquí: la aplica el dueño/devops.
-- Invariantes de la sección 7 reforzados en la propia base de datos.

BEGIN;

CREATE TABLE personas (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name              text        NOT NULL,
    lora_trigger      text        NOT NULL,
    lora_path         text,
    apparent_age_min  integer     NOT NULL,
    description       text        NOT NULL DEFAULT '',
    created_at        timestamptz NOT NULL DEFAULT now(),
    -- Sec. 7.1: personaje claramente adulto.
    CONSTRAINT personas_adult_age CHECK (apparent_age_min >= 25)
);

CREATE TABLE backends (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name           text    NOT NULL UNIQUE,
    type           text    NOT NULL,
    endpoint       text    NOT NULL,
    adult_allowed  boolean NOT NULL DEFAULT false,
    active         boolean NOT NULL DEFAULT true,
    CONSTRAINT backends_type CHECK (type IN ('runpod_pod', 'runpod_serverless', 'local', 'other')),
    -- Sec. 7.5: los backends de RunPod se registran siempre con adult_allowed = false.
    CONSTRAINT backends_runpod_never_adult CHECK (type NOT LIKE 'runpod%' OR adult_allowed = false)
);

CREATE TABLE jobs (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    persona_id     uuid NOT NULL REFERENCES personas(id),
    type           text NOT NULL,
    content_rating text NOT NULL DEFAULT 'sfw',
    intended_use   text NOT NULL DEFAULT 'internal',
    prompt         text NOT NULL,
    negative_prompt text NOT NULL DEFAULT '',
    seed           bigint NOT NULL,
    workflow_name  text NOT NULL,
    model          text,
    lora           text,
    priority       integer NOT NULL DEFAULT 5,
    backend_id     uuid REFERENCES backends(id),
    status         text NOT NULL DEFAULT 'queued',
    error          text,
    created_at     timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT jobs_type CHECK (type IN ('image', 'video', 'sequence')),
    CONSTRAINT jobs_rating CHECK (content_rating IN ('sfw', 'adult')),
    CONSTRAINT jobs_status CHECK (status IN ('queued', 'running', 'done', 'failed', 'blocked')),
    CONSTRAINT jobs_use CHECK (intended_use IN
        ('internal', 'fanvue_profile', 'fanvue_banner', 'fanvue_intro', 'instagram', 'tiktok')),
    -- Sec. 7.6: perfil público, banner, intro de Fanvue, Instagram y TikTok: solo sfw.
    CONSTRAINT jobs_public_use_sfw CHECK (intended_use = 'internal' OR content_rating = 'sfw')
);
CREATE INDEX jobs_status_idx ON jobs (status, created_at);

CREATE TABLE assets (
    id                uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id            uuid NOT NULL REFERENCES jobs(id),
    r2_key            text NOT NULL UNIQUE,
    kind              text NOT NULL,
    width             integer,
    height            integer,
    duration_s        numeric,
    watermark_applied boolean NOT NULL DEFAULT false,
    review_status     text NOT NULL DEFAULT 'pending',
    reviewer          text,
    reviewed_at       timestamptz,
    notes             text,
    created_at        timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT assets_review_status CHECK (review_status IN ('pending', 'approved', 'rejected')),
    -- El prefijo en R2 siempre coincide con el estado de revisión.
    CONSTRAINT assets_prefix_matches_status CHECK (split_part(r2_key, '/', 1) = review_status)
);
CREATE INDEX assets_review_idx ON assets (review_status);

CREATE TABLE audit_log (
    id           bigserial PRIMARY KEY,
    entity       text        NOT NULL,
    entity_id    text        NOT NULL,
    action       text        NOT NULL,
    actor        text        NOT NULL,
    payload_json jsonb       NOT NULL DEFAULT '{}'::jsonb,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX audit_entity_idx ON audit_log (entity, entity_id);

-- ---------------------------------------------------------------------------
-- audit_log: solo inserción (sec. 6 y 7.7)
-- ---------------------------------------------------------------------------
CREATE FUNCTION audit_log_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_log es de solo inserción (% no permitido)', TG_OP
        USING ERRCODE = 'insufficient_privilege';
END $$;

CREATE TRIGGER audit_log_no_update_delete
    BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_append_only();
CREATE TRIGGER audit_log_no_truncate
    BEFORE TRUNCATE ON audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION audit_log_append_only();

-- ---------------------------------------------------------------------------
-- Sec. 7.5: un job adult solo puede ir a un backend con adult_allowed = true
-- ---------------------------------------------------------------------------
CREATE FUNCTION jobs_enforce_routing() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    b backends%ROWTYPE;
BEGIN
    IF NEW.status IN ('queued', 'running', 'done') THEN
        IF NEW.backend_id IS NULL THEN
            RAISE EXCEPTION 'job % sin backend no puede estar en estado %', NEW.id, NEW.status;
        END IF;
        SELECT * INTO b FROM backends WHERE id = NEW.backend_id;
        IF NEW.content_rating = 'adult' AND NOT b.adult_allowed THEN
            RAISE EXCEPTION 'job adult no puede asignarse al backend % (adult_allowed=false)', b.name;
        END IF;
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER jobs_routing
    BEFORE INSERT OR UPDATE ON jobs
    FOR EACH ROW EXECUTE FUNCTION jobs_enforce_routing();

-- ---------------------------------------------------------------------------
-- Sec. 7.3 / 7.4 / 7.7: aprobación solo con watermark y revisor; todo auditado
-- ---------------------------------------------------------------------------
CREATE FUNCTION assets_enforce_review() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.review_status <> 'pending' THEN
            RAISE EXCEPTION 'un asset nace siempre en pending';
        END IF;
        RETURN NEW;
    END IF;

    IF NEW.review_status <> OLD.review_status THEN
        IF OLD.review_status <> 'pending' THEN
            RAISE EXCEPTION 'asset % ya revisado (%); no se puede cambiar', OLD.id, OLD.review_status;
        END IF;
        IF NEW.reviewer IS NULL OR btrim(NEW.reviewer) = '' THEN
            RAISE EXCEPTION 'la revisión requiere un revisor humano explícito';
        END IF;
        IF NEW.review_status = 'approved' AND NEW.watermark_applied IS NOT TRUE THEN
            RAISE EXCEPTION 'asset % sin watermark_applied no puede pasar a approved', OLD.id;
        END IF;
        NEW.reviewed_at := COALESCE(NEW.reviewed_at, now());
    ELSIF NEW.watermark_applied IS DISTINCT FROM OLD.watermark_applied
          AND OLD.review_status <> 'pending' THEN
        RAISE EXCEPTION 'no se modifica watermark_applied de un asset ya revisado';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER assets_review_guard
    BEFORE INSERT OR UPDATE ON assets
    FOR EACH ROW EXECUTE FUNCTION assets_enforce_review();

-- Trazabilidad: prompt, seed, modelo, LoRA, backend y revisor en audit_log.
CREATE FUNCTION assets_write_audit() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    j jobs%ROWTYPE;
    bname text;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.review_status = OLD.review_status THEN
        RETURN NEW;
    END IF;
    SELECT * INTO j FROM jobs WHERE id = NEW.job_id;
    SELECT name INTO bname FROM backends WHERE id = j.backend_id;
    INSERT INTO audit_log (entity, entity_id, action, actor, payload_json)
    VALUES (
        'asset', NEW.id::text,
        CASE WHEN TG_OP = 'INSERT' THEN 'asset.created' ELSE 'asset.' || NEW.review_status END,
        CASE WHEN TG_OP = 'INSERT' THEN 'worker' ELSE NEW.reviewer END,
        jsonb_build_object(
            'job_id', j.id, 'prompt', j.prompt, 'negative_prompt', j.negative_prompt,
            'seed', j.seed, 'workflow_name', j.workflow_name, 'model', j.model,
            'lora', j.lora, 'backend', bname, 'content_rating', j.content_rating,
            'r2_key', NEW.r2_key, 'watermark_applied', NEW.watermark_applied,
            'reviewer', NEW.reviewer, 'notes', NEW.notes));
    RETURN NEW;
END $$;

CREATE TRIGGER assets_audit
    AFTER INSERT OR UPDATE ON assets
    FOR EACH ROW EXECUTE FUNCTION assets_write_audit();

COMMIT;
