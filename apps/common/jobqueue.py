"""Cola Redis con prioridad y reintentos con backoff.

Menor número de prioridad = se atiende antes; a igual prioridad, FIFO.
Solo transporta ids de job: la fuente de verdad es Postgres.
La cola NO valida cumplimiento: quien encola es el servicio de jobs, que
siempre pasa antes por el Compliance Gate (ver apps/api/service.py).
"""

from __future__ import annotations

import time
from typing import Any

import redis

READY = "studio:queue:ready"
DELAYED = "studio:queue:delayed"
ATTEMPTS = "studio:queue:attempts"
_PRIORITY_SPAN = 10**13  # ms; separa prioridades sin mezclar tiempos


class JobQueue:
    def __init__(self, client: redis.Redis, max_attempts: int = 3, backoff_s: float = 5.0):
        self.r: Any = client  # redis-py tipa mal el cliente síncrono (Awaitable | T)
        self.max_attempts = max_attempts
        self.backoff_s = backoff_s

    @staticmethod
    def _now_ms() -> int:
        return int(time.time() * 1000)

    def enqueue(self, job_id: str, priority: int = 5) -> None:
        score = priority * _PRIORITY_SPAN + self._now_ms()
        self.r.zadd(READY, {job_id: score})

    def _promote_due(self, priority: int = 5) -> None:
        due = self.r.zrangebyscore(DELAYED, 0, self._now_ms())
        for member in due:
            if self.r.zrem(DELAYED, member):  # solo uno de los workers lo gana
                text = member.decode() if isinstance(member, bytes) else str(member)
                job_id, _, prio = text.partition("|")
                self.enqueue(job_id, int(prio or priority))

    def pop(self) -> str | None:
        self._promote_due()
        res = self.r.zpopmin(READY, 1)
        if not res:
            return None
        member = res[0][0]
        return member.decode() if isinstance(member, bytes) else str(member)

    def attempts(self, job_id: str) -> int:
        v = self.r.hget(ATTEMPTS, job_id)
        return int(v) if v else 0

    def fail(self, job_id: str, priority: int = 5) -> bool:
        """Registra un fallo. True si se reprograma; False si se agotaron los intentos."""
        n = int(self.r.hincrby(ATTEMPTS, job_id, 1))
        if n >= self.max_attempts:
            self.r.hdel(ATTEMPTS, job_id)
            return False
        delay_ms = int(self.backoff_s * 1000 * (2 ** (n - 1)))
        self.r.zadd(DELAYED, {f"{job_id}|{priority}": self._now_ms() + delay_ms})
        return True

    def done(self, job_id: str) -> None:
        self.r.hdel(ATTEMPTS, job_id)

    def size(self) -> int:
        return int(self.r.zcard(READY))
