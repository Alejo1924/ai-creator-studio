from __future__ import annotations

from typing import Any

import pytest

from apps.common.ports import InMemoryStorage
from core.storage import R2Storage, StorageError, make_storage, validate_key


class FakeS3:
    """Mock del cliente boto3 S3 (sin red)."""

    def __init__(self) -> None:
        self.objs: dict[str, bytes] = {}
        self.acls: list[str] = []
        self.presign_expiry: list[int] = []

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, ContentType: str, ACL: str) -> None:
        self.acls.append(ACL)
        self.objs[Key] = Body

    def copy_object(self, *, Bucket: str, Key: str, ACL: str, CopySource: dict[str, str]) -> None:
        self.acls.append(ACL)
        self.objs[Key] = self.objs[CopySource["Key"]]

    def delete_object(self, *, Bucket: str, Key: str) -> None:
        del self.objs[Key]

    def head_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        if Key not in self.objs:
            err = Exception("nf")
            err.response = {"Error": {"Code": "404"}}  # type: ignore[attr-defined]
            raise err
        return {}

    def generate_presigned_url(self, op: str, Params: dict[str, str], ExpiresIn: int) -> str:
        self.presign_expiry.append(ExpiresIn)
        return f"https://r2.test/{Params['Key']}?sig=x&exp={ExpiresIn}"


def _s() -> tuple[R2Storage, FakeS3]:
    c = FakeS3()
    return R2Storage(c, "bucket-privado"), c


def test_put_move_exists_flow_and_private_acl() -> None:
    s, c = _s()
    s.put("pending/j1/a1.png", b"x", "image/png")
    assert s.exists("pending/j1/a1.png")
    s.move("pending/j1/a1.png", "approved/j1/a1.png")
    assert s.exists("approved/j1/a1.png") and not s.exists("pending/j1/a1.png")
    s.move("approved/j1/a1.png", "rejected/j1/a1.png")
    assert s.exists("rejected/j1/a1.png")
    assert set(c.acls) == {"private"}


@pytest.mark.parametrize("req,expected", [(900, 300), (60, 60), (0, 1), (-5, 1)])
def test_presigned_is_short_lived(req: int, expected: int) -> None:
    s, c = _s()
    s.put("pending/a/b.png", b"x")
    s.presigned_get("pending/a/b.png", req)
    assert c.presign_expiry == [expected]


@pytest.mark.parametrize("key", ["", "public/a.png", "pending/", "pending//a", "pending/../x",
                                 "/pending/a", "approved/a/", "pending/a b.png", "x/pending/a"])
def test_invalid_keys_rejected(key: str) -> None:
    s, _ = _s()
    with pytest.raises(StorageError):
        validate_key(key)
    with pytest.raises(StorageError):
        s.presigned_get(key)
    with pytest.raises(StorageError):
        s.exists(key)


def test_new_uploads_only_to_pending() -> None:
    s, _ = _s()
    with pytest.raises(StorageError):
        s.put("approved/j/a.png", b"x")


def test_exists_propagates_non_404_errors() -> None:
    class Boom(FakeS3):
        def head_object(self, **kw: Any) -> dict[str, Any]:
            raise RuntimeError("red caída")

    with pytest.raises(RuntimeError):
        R2Storage(Boom(), "b").exists("pending/a/b.png")


def test_make_storage_falls_back_to_mock_when_not_configured() -> None:
    assert isinstance(make_storage({}), InMemoryStorage)
    assert isinstance(make_storage({"R2_BUCKET": "b"}), InMemoryStorage)
    with pytest.raises(StorageError):
        R2Storage(FakeS3(), "")
