"""Storage R2 (contrato 03). Bucket PRIVADO: solo URLs prefirmadas cortas (sec. 7.8).

Prefijos: pending/ (recién generado), approved/ y rejected/ (tras revisión humana).
Nada se sirve públicamente; no existe ACL pública ni URL permanente.
"""

from __future__ import annotations

import os
import re
from typing import Any

from apps.common.ports import InMemoryStorage, Storage

PREFIXES = ("pending", "approved", "rejected")
MAX_PRESIGN_S = 300
_KEY = re.compile(r"^(pending|approved|rejected)/[A-Za-z0-9][A-Za-z0-9._/-]*$")


class StorageError(ValueError):
    pass


def validate_key(key: str) -> str:
    """Clave válida: prefijo permitido, sin '..', sin '//', sin barra final."""
    if not _KEY.match(key) or ".." in key or "//" in key or key.endswith("/"):
        raise StorageError(f"clave de storage inválida: {key!r}")
    return key


class R2Storage:
    """Cliente S3-compatible (boto3) para R2. El cliente se inyecta (mock en tests)."""

    def __init__(self, client: Any, bucket: str):
        if not bucket:
            raise StorageError("bucket vacío")
        self._c = client
        self._bucket = bucket

    def put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        validate_key(key)
        if not key.startswith("pending/"):
            raise StorageError("las subidas nuevas van solo a pending/")
        self._c.put_object(Bucket=self._bucket, Key=key, Body=data, ContentType=content_type,
                           ACL="private")

    def move(self, src_key: str, dst_key: str) -> None:
        validate_key(src_key)
        validate_key(dst_key)
        self._c.copy_object(Bucket=self._bucket, Key=dst_key, ACL="private",
                            CopySource={"Bucket": self._bucket, "Key": src_key})
        self._c.delete_object(Bucket=self._bucket, Key=src_key)

    def presigned_get(self, key: str, expires_s: int = MAX_PRESIGN_S) -> str:
        validate_key(key)
        return str(self._c.generate_presigned_url(
            "get_object", Params={"Bucket": self._bucket, "Key": key},
            ExpiresIn=max(1, min(int(expires_s), MAX_PRESIGN_S))))

    def exists(self, key: str) -> bool:
        validate_key(key)
        try:
            self._c.head_object(Bucket=self._bucket, Key=key)
        except Exception as exc:  # botocore ClientError 404 -> no existe
            code = getattr(exc, "response", {}).get("Error", {}).get("Code")
            if code in ("404", "NoSuchKey", "NotFound"):
                return False
            raise
        return True


def make_storage(env: dict[str, str] | None = None) -> Storage:
    """R2 real si el entorno trae las 4 variables R2_*; si no, mock en memoria."""
    e = os.environ if env is None else env
    names = ("R2_ENDPOINT", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_BUCKET")
    if not all(e.get(n) for n in names):
        return InMemoryStorage()
    import boto3  # import tardío: solo con cuentas configuradas

    client = boto3.client(
        "s3", endpoint_url=e["R2_ENDPOINT"], aws_access_key_id=e["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=e["R2_SECRET_ACCESS_KEY"], region_name="auto")
    return R2Storage(client, e["R2_BUCKET"])
