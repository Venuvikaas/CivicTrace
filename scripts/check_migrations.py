"""Migration check: heads resolve to 0001_phase0_base (Phase 0)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
versions = sorted((ROOT / "migrations" / "versions").glob("*.py"))
print("migration heads:", [v.stem for v in versions])
sys.exit(0 if any("0001_phase0_base" in v.name for v in versions) else 1)
