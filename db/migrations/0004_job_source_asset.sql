-- 0004_job_source_asset.sql (MH-216). Solo aditiva.
-- I2V: el job de vídeo referencia el asset de origen (de la BD, nunca un nombre de archivo
-- libre). El worker solo acepta assets approved. NO se aplica desde aquí: la aplica el
-- dueño/devops después de 0003.

BEGIN;

ALTER TABLE jobs ADD COLUMN source_asset_id uuid REFERENCES assets (id);

COMMIT;
