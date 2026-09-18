"""Framework-independent domain primitives (Phase 0 placeholder).

Full entities land Phase 1+ per EXECUTION.md §6. This module only fixes
package layout and shared value-object conventions early.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass


def new_id() -> str:
    """UUIDv7 if available, else UUIDv4 hex fallback (API rule: UUIDv7 identifiers)."""
    fn = getattr(uuid, "uuid7", None)
    return str(fn()) if fn else str(uuid.uuid4())


RFC3339_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")


@dataclass(frozen=True)
class VersionedAggregate:
    id: str
    version_no: int
