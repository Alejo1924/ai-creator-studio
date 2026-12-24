"""Hash SHA-256 del dataset y del LoRA para audit_log (trazabilidad, req. 7.7)."""
from __future__ import annotations

import hashlib
from pathlib import Path


def hash_file(path: Path | str) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def hash_dir(path: Path | str) -> str:
    """Hash estable de una carpeta: nombres relativos + hash de cada archivo, en orden."""
    root = Path(path)
    if not root.is_dir():
        raise FileNotFoundError(str(root))
    h = hashlib.sha256()
    for p in sorted(x for x in root.rglob("*") if x.is_file()):
        h.update(p.relative_to(root).as_posix().encode())
        h.update(hash_file(p).encode())
    return h.hexdigest()
