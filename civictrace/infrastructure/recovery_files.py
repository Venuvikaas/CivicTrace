"""Read-only source inventories and checked copies into fresh restore directories."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path, PurePosixPath


class RecoveryFileError(ValueError):
    """Static recovery diagnostics; no raw evidence bytes or credentials."""


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def object_path(root: Path, key: str) -> Path:
    value = PurePosixPath(key)
    if not key or value.is_absolute() or ".." in value.parts or "\\" in key or ":" in key:
        raise RecoveryFileError("unsafe_object_key")
    path = root.joinpath(*value.parts)
    resolved = path.resolve(strict=True)
    if root.resolve() not in resolved.parents or not resolved.is_file():
        raise RecoveryFileError("unsafe_object_key")
    cursor = path
    while cursor != root:
        if cursor.is_symlink() or (hasattr(cursor, "is_junction") and cursor.is_junction()):
            raise RecoveryFileError("linked_object_refused")
        cursor = cursor.parent
    return resolved


def inventory(root: Path) -> dict[str, str]:
    if (
        not root.is_dir()
        or root.is_symlink()
        or (hasattr(root, "is_junction") and root.is_junction())
    ):
        raise RecoveryFileError("existing_regular_store_required")
    result = {}
    for path in root.rglob("*"):
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise RecoveryFileError("linked_object_refused")
        if path.is_file():
            key = path.relative_to(root).as_posix()
            result[key] = file_hash(object_path(root, key))
    return result


def copy_objects(source: Path, target: Path, expected: dict[str, str]) -> None:
    target.mkdir()
    for key in expected:
        checked_source = object_path(source, key)
        destination = target.joinpath(*PurePosixPath(key).parts)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(checked_source, destination)
    if inventory(target) != expected:
        raise RecoveryFileError("object_copy_mismatch")
