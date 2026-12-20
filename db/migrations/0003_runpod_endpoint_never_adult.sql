-- 0003_runpod_endpoint_never_adult.sql (MH-118, req. 7.5). Solo aditiva.
-- Un backend cuyo endpoint o nombre contenga 'runpod' nunca puede ser adult_allowed,
-- aunque su type sea 'other'. NO se aplica desde aquí: la aplica el dueño/devops.

BEGIN;

ALTER TABLE backends ADD CONSTRAINT backends_runpod_host_never_adult
    CHECK ((endpoint NOT ILIKE '%runpod%' AND name NOT ILIKE '%runpod%') OR adult_allowed = false);

COMMIT;
