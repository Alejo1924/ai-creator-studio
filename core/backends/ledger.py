"""Libro de gasto de RunPod por tramos (MH-219): tope total, diario y propio de cada tramo.

Solo suma lo registrado: el gasto real hay que contrastarlo con la consola de RunPod. El libro es
append-only (un JSON por línea). Los topes de código del worker (3 USD/job, 5 USD/día) no se
tocan aquí: se respetan como topes adicionales (`daily_cap`, `job_cap`); subirlos es del dueño.
"""
from __future__ import annotations

import json
import math
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path

TOTAL_CAP_USD = 15.0
DAILY_CAP_USD = 5.0  # espejo de RUNPOD_MAX_COST_PER_DAY_USD (def.)
JOB_CAP_USD = 3.0  # espejo de RUNPOD_MAX_COST_PER_JOB_USD (def.)
# Tope propio de cada tramo (suman 8,5; el resto de los 15 queda como reserva de reintentos).
TRAMO_CAPS: dict[str, float] = {"paso1": 0.50, "A": 2.00, "C1": 2.50, "C2": 2.50, "D": 1.00}
LEDGER_ENV = "RUNPOD_SPEND_LEDGER"
# Tramos que pueden arrancar con el libro vacío; los demás exigen gasto previo registrado.
FIRST_TRAMOS = frozenset({"paso1", "A"})


class LedgerError(RuntimeError):
    pass


def ledger_path(env: Mapping[str, str] | None = None) -> Path:
    """Ruta ABSOLUTA y fija del libro: RUNPOD_SPEND_LEDGER (debe ser absoluta) o, si no está, el
    archivo `runpod_spend.jsonl` en la raíz del repo (independiente del directorio de trabajo)."""
    raw = ((env if env is not None else os.environ).get(LEDGER_ENV) or "").strip()
    if raw:
        p = Path(raw)
        if not p.is_absolute():
            raise LedgerError(f"{LEDGER_ENV} debe ser una ruta absoluta")
        return p
    return Path(__file__).resolve().parents[2] / "runpod_spend.jsonl"


@dataclass(frozen=True)
class Entry:
    day: str
    tramo: str
    usd: float
    pod_id: str


class SpendLedger:
    def __init__(self, path: Path | str, *, total_cap: float = TOTAL_CAP_USD,
                 daily_cap: float = DAILY_CAP_USD, job_cap: float = JOB_CAP_USD) -> None:
        self.path = Path(path)
        if total_cap > TOTAL_CAP_USD:
            raise LedgerError(f"el tope total no puede pasar de {TOTAL_CAP_USD} USD")
        self.total_cap, self.daily_cap, self.job_cap = total_cap, daily_cap, job_cap

    def entries(self) -> list[Entry]:
        if not self.path.exists():
            return []
        out = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                d = json.loads(line)
                out.append(Entry(d["day"], d["tramo"], float(d["usd"]), d.get("pod_id", "")))
        return out

    def spent_total(self) -> float:
        return sum(e.usd for e in self.entries())

    def spent_tramo(self, tramo: str) -> float:
        return sum(e.usd for e in self.entries() if e.tramo == tramo)

    def spent_day(self, day: date) -> float:
        return sum(e.usd for e in self.entries() if e.day == day.isoformat())

    def allowance(self, tramo: str, day: date) -> float:
        """USD que el tramo puede gastar hoy en UN pod/job: el mínimo de todos los topes.

        0 o menos => el tramo no puede arrancar."""
        if tramo not in TRAMO_CAPS:
            raise LedgerError(f"tramo desconocido: {tramo}")
        room = min(
            TRAMO_CAPS[tramo] - self.spent_tramo(tramo),
            self.total_cap - self.spent_total(),
            self.daily_cap - self.spent_day(day),
            self.job_cap,
        )
        return max(0.0, round(room, 4))

    def record(self, tramo: str, usd: float, day: date, pod_id: str = "") -> None:
        if tramo not in TRAMO_CAPS:
            raise LedgerError(f"tramo desconocido: {tramo}")
        if not math.isfinite(usd) or usd < 0:
            raise LedgerError("el gasto debe ser un número >= 0")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"day": day.isoformat(), "tramo": tramo, "usd": round(usd, 4),
                                "pod_id": pod_id}) + "\n")


def require_allowance(ledger: SpendLedger, tramo: str, day: date, hard_cap_usd: float) -> float:
    """Guarda previa a gastar: LedgerError si el tramo no tiene margen o el tope pedido lo excede.

    Los tramos posteriores a A fallan si el libro falta o está vacío (no se puede saber lo gastado)."""
    if tramo not in FIRST_TRAMOS and not ledger.entries():
        raise LedgerError("libro de gasto ausente o vacío: un tramo posterior a A no puede arrancar")
    allowed = ledger.allowance(tramo, day)
    if allowed <= 0:
        raise LedgerError(f"el tramo {tramo} no tiene margen de gasto (allowance={allowed})")
    if hard_cap_usd > allowed + 1e-9:
        raise LedgerError(f"hard_cap {hard_cap_usd} supera el margen permitido {allowed}")
    return allowed


def main(argv: list[str] | None = None) -> int:
    """python -m core.backends.ledger status|allowance TRAMO|record TRAMO USD [--pod ID]"""
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["status", "allowance", "record"])
    p.add_argument("tramo", nargs="?")
    p.add_argument("usd", nargs="?", type=float)
    p.add_argument("--pod", default="")
    p.add_argument("--ledger", default=None, help=f"ruta absoluta; por defecto {LEDGER_ENV}")
    a = p.parse_args(argv)
    try:
        lg, today = SpendLedger(a.ledger or ledger_path()), date.today()
        if a.cmd == "status":
            print(json.dumps({"total": lg.spent_total(), "today": lg.spent_day(today),
                              "total_cap": lg.total_cap, "daily_cap": lg.daily_cap}))
        elif a.cmd == "allowance" and a.tramo:
            print(require_allowance(lg, a.tramo, today, 1e-9))
        elif a.cmd == "record" and a.tramo and a.usd is not None:
            lg.record(a.tramo, a.usd, today, a.pod)
            print(json.dumps({"total": lg.spent_total()}))
        else:
            p.error("faltan argumentos")
    except LedgerError as e:  # exit != 0: el tramo no puede arrancar
        print(f"BLOQUEADO: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
