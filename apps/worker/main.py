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
from core.storage import make_storage

log = logging.getLogger("worker")


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    queue = JobQueue(redis.Redis.from_url(os.environ["REDIS_URL"]))
    gate = load_gate()
    storage = make_storage()
    if isinstance(storage, InMemoryStorage):
        log.warning("Usando almacenamiento mock (R2 sin configurar)")
    log.warning("Usando mock de ComfyUI (proveedor sin configurar)")
    comfy, wm = MockComfyClient(), MockWatermarker()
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
