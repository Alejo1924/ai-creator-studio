-- 0002_job_cost.sql  (MH-134, hito 9)  Costo por job (RunPod Serverless). Solo aditiva.
-- NO se aplica desde aquí: la aplica el dueño/devops después de 0001.

BEGIN;

ALTER TABLE jobs ADD COLUMN cost_usd numeric(12, 6);
ALTER TABLE jobs ADD CONSTRAINT jobs_cost_non_negative CHECK (cost_usd IS NULL OR cost_usd >= 0);

COMMIT;
