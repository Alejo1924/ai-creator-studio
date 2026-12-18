"""Bucle del worker. Ejecutar: python -m apps.worker.main

Mientras no existan cuentas reales (RunPod/R2) usa los mocks de apps.common.ports.
"""

from __future__ import annotations

import logging
import os
import time

import redis

from apps.common.db import connect
from apps.common.gate import load_gate
from apps.common.jobqueue import JobQueue
from apps.common.notifier import load_notifier
from apps.common.ports import InMemoryStorage, MockComfyClient, MockWatermarker
from apps.worker.processor import process_job

log = logging.getLogger("worker")


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    queue = JobQueue(redis.Redis.from_url(os.environ["REDIS_URL"]))
    gate = load_gate()
    log.warning("Usando mocks de ComfyUI y R2 (proveedores sin configurar)")
    comfy, wm, storage = MockComfyClient(), MockWatermarker(), InMemoryStorage()
    notifier = load_notifier()
    conn = connect()
    while True:
        job_id = queue.pop()
        if job_id is None:
            time.sleep(1)
            continue
        result = process_job(conn, queue, job_id, comfy, wm, storage, gate, notifier)
        log.info("job %s -> %s", job_id, result)


if __name__ == "__main__":
    main()
