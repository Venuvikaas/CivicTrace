"""Object-store port: content-addressed immutable buckets.

Filesystem driver for dev/test (`CIVICTRACE_STORE_PATH`); S3-compatible driver
for production (MinIO or S3 with Object Lock). Database stores hashes, keys,
media facts, lineage and authorization scope — never credentials. Reads are
always server-mediated; the browser never receives bucket credentials.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol


class StoreError(RuntimeError):
    pass


class ObjectStore(Protocol):
    def put_if_absent(self, key: str, content: bytes) -> bool:
        """Store bytes; return True if newly written, False if key existed."""
        ...

    def get(self, key: str) -> bytes: ...

    def exists(self, key: str) -> bool: ...

    def local_path(self, key: str) -> Path | None:
        """Filesystem path when directly servable, else None (stream via get)."""
        ...


class FilesystemObjectStore:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if self.root.resolve() not in p.parents and p != self.root.resolve():
            raise StoreError(f"path traversal rejected: {key}")
        return p

    def put_if_absent(self, key: str, content: bytes) -> bool:
        p = self._path(key)
        if p.exists():
            return False
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(p.suffix + ".tmp")
            tmp.write_bytes(content)
            tmp.replace(p)  # atomic on same filesystem; never mutates existing
        except OSError as e:
            raise StoreError(f"store write failed: {e}") from e
        return True

    def get(self, key: str) -> bytes:
        try:
            return self._path(key).read_bytes()
        except OSError as e:
            raise StoreError(f"store read failed: {e}") from e

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

    def local_path(self, key: str) -> Path | None:
        p = self._path(key)
        return p if p.exists() else None


class S3ObjectStore:
    """Production driver: conditional create + Object Lock configured on bucket."""

    def __init__(self, endpoint_url: str, bucket: str) -> None:
        try:
            import boto3  # type: ignore[import-untyped]
        except ImportError as e:
            raise StoreError("boto3 required for S3 object storage") from e
        self.client = boto3.client("s3", endpoint_url=endpoint_url or None)
        self.bucket = bucket

    def put_if_absent(self, key: str, content: bytes) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return False
        except Exception:  # noqa: S110 -- absent key is the expected path, nothing to log
            pass
        try:
            # Buckets carry Object Lock (compliance) so accepted bytes are WORM.
            self.client.put_object(Bucket=self.bucket, Key=key, Body=content)
        except Exception as e:
            raise StoreError(f"s3 write failed: {e}") from e
        return True

    def get(self, key: str) -> bytes:
        try:
            body = self.client.get_object(Bucket=self.bucket, Key=key)["Body"].read()
            return bytes(body)
        except Exception as e:
            raise StoreError(f"s3 read failed: {e}") from e

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False

    def local_path(self, key: str) -> Path | None:
        return None


def default_store() -> ObjectStore:
    """Filesystem unless S3 driver explicitly selected (CIVICTRACE_STORE=s3)."""
    if os.environ.get("CIVICTRACE_STORE") == "s3":
        from apps.api.config import settings

        return S3ObjectStore(
            settings.s3_endpoint_url, os.environ.get("S3_BUCKET_ORIGINALS", "civictrace-originals")
        )
    return FilesystemObjectStore(os.environ.get("CIVICTRACE_STORE_PATH", "./var/store"))
