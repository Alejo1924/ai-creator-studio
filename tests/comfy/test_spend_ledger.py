from datetime import date
from pathlib import Path

import pytest

from core.backends.ledger import TOTAL_CAP_USD, TRAMO_CAPS, LedgerError, SpendLedger
from core.comfy.hashing import hash_dir, hash_file

D1, D2, D3 = date(2026, 12, 22), date(2026, 12, 23), date(2026, 12, 24)


def test_plan_caps_fit_inside_total() -> None:
    assert sum(TRAMO_CAPS.values()) <= TOTAL_CAP_USD
    assert TOTAL_CAP_USD == 15.0


def test_allowance_is_min_of_tramo_total_day_and_job(tmp_path: Path) -> None:
    lg = SpendLedger(tmp_path / "l.jsonl")
    assert lg.allowance("C1", D1) == 2.5  # tramo < job (3)
    lg.record("paso1", 0.4, D1, "p0")
    lg.record("A", 1.8, D1, "p1")
    assert lg.allowance("C1", D1) == pytest.approx(2.5)  # aún cabe en el día (5-2,2=2,8)
    assert lg.allowance("C1", D1) <= 5 - 2.2
    lg.record("C1", 2.4, D1, "p2")  # día 1 = 4,6 USD
    assert lg.allowance("C2", D1) == pytest.approx(0.4)  # tope diario 5
    assert lg.allowance("C2", D2) == 2.5  # al día siguiente vuelve
    assert lg.allowance("A", D2) == pytest.approx(0.2)  # el tramo A ya gastó 1,8 de 2,0


def test_total_never_exceeds_15(tmp_path: Path) -> None:
    lg = SpendLedger(tmp_path / "l.jsonl")
    for i, tramo in enumerate(["A", "C1", "C2", "D"]):
        lg.record(tramo, TRAMO_CAPS[tramo], date(2026, 12, 22 + i))
    lg.record("paso1", 0.5, D3)
    # forzando gasto extra (reintentos) el total acota
    lg2 = SpendLedger(tmp_path / "l2.jsonl", total_cap=TOTAL_CAP_USD)
    for i in range(6):
        lg2.record("C1", 2.5, date(2026, 12, 20 + i))
    assert lg2.allowance("A", date(2026, 12, 30)) == 0.0
    with pytest.raises(LedgerError):
        SpendLedger(tmp_path / "x", total_cap=20.0)


def test_unknown_tramo_and_bad_values(tmp_path: Path) -> None:
    lg = SpendLedger(tmp_path / "l.jsonl")
    with pytest.raises(LedgerError):
        lg.allowance("Z", D1)
    with pytest.raises(LedgerError):
        lg.record("A", -1, D1)
    with pytest.raises(LedgerError):
        lg.record("A", float("nan"), D1)


def test_hashes_are_stable_and_change_with_content(tmp_path: Path) -> None:
    d = tmp_path / "ds"
    d.mkdir()
    (d / "a.png").write_bytes(b"1")
    (d / "a.txt").write_text("pers0na_ai, x")
    h1 = hash_dir(d)
    assert h1 == hash_dir(d) and len(h1) == 64 and hash_file(d / "a.png") != hash_file(d / "a.txt")
    (d / "a.png").write_bytes(b"2")
    assert hash_dir(d) != h1
    with pytest.raises(FileNotFoundError):
        hash_dir(tmp_path / "no")
