"""Release manifest generator: `python scripts/gen_release_manifest.py
--package build/canonical.zip --out build/release-manifest.json`.

Binds one mint point for a release candidate: git SHA, demo package hash
(+ its verify verdict), canonical fixture manifest hash, eval report
hashes, Helm chart version, and explicitly-passed container tags. Anything
absent is recorded as absent — never fabricated. Unsigned by default; a
release signer may append an external signature out of band.

Fail-closed provenance: generation refuses to run on a dirty working tree
(see _git_dirty), so a manifest can never bind a clean commit SHA to
modified sources. `generated_at` timestamps the mint, so two manifests
minted from the same tree differ in bytes; reproducibility lives in the
bound artifact hashes, not in the manifest bytes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from civictrace.application.export import verify_package_bytes  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_sha() -> str:
    try:
        out = subprocess.run(  # noqa: S603
            ["git", "rev-parse", "HEAD"],  # noqa: S607
            capture_output=True,
            text=True,
            cwd=ROOT,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    sha = out.stdout.strip() if out.returncode == 0 else ""
    return sha or "unknown"


def _git_dirty(path: Path = ROOT) -> bool:
    """True when the checkout differs from HEAD — or git cannot tell.

    Any `git status --porcelain` output (modified, staged, or untracked
    files) counts as dirty, as does a missing git binary / non-repo path:
    a manifest must never claim a clean-tree binding it cannot verify.
    """
    try:
        out = subprocess.run(  # noqa: S603
            ["git", "status", "--porcelain"],  # noqa: S607
            capture_output=True,
            text=True,
            cwd=path,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return True
    if out.returncode != 0:
        return True
    return bool(out.stdout.strip())


def _existing(path: Path) -> Path | None:
    return path if path.is_file() else None


def main() -> int:
    ap = argparse.ArgumentParser(prog="civictrace release-manifest")
    ap.add_argument("--package", required=True, help="demo export package zip")
    ap.add_argument("--out", required=True, help="manifest output path")
    ap.add_argument(
        "--image-tag", action="append", default=[], help="container image tag (repeatable)"
    )
    ap.add_argument("--eval-reports", default="evals/reports", help="eval reports directory")
    args = ap.parse_args()

    if _git_dirty():
        print("refusing release manifest: working tree is dirty (commit or stash first)")
        return 1

    package = Path(args.package)
    if not package.is_file():
        print(f"package not found: {package}")
        return 2
    package_bytes = package.read_bytes()
    verification = verify_package_bytes(package_bytes)
    if not verification["ok"]:
        print("package verification failed: " + "; ".join(verification["errors"]))
        return 1

    fixture_manifest = ROOT / "fixtures" / "canonical_case" / "manifest.json"
    chart_file = ROOT / "deploy" / "helm" / "Chart.yaml"
    artifacts: list[dict[str, str]] = [
        {"path": str(package), "sha256": hashlib.sha256(package_bytes).hexdigest()},
    ]
    for candidate in (fixture_manifest,):
        found = _existing(candidate)
        artifacts.append(
            {
                "path": str(candidate.relative_to(ROOT)),
                "sha256": _sha256_file(found) if found else "absent",
            }
        )

    reports_dir = Path(args.eval_reports)
    eval_reports: list[dict[str, str]] = []
    if reports_dir.is_dir():
        for report in sorted(reports_dir.glob("*.json")):
            eval_reports.append({"path": report.name, "sha256": _sha256_file(report)})

    chart_version = "absent"
    if chart_file.is_file():
        for line in chart_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("version:"):
                chart_version = line.split(":", 1)[1].strip()
                break

    manifest = {
        "generated_at": datetime.now(UTC).isoformat(),
        "git_sha": _git_sha(),
        # Always true when written: main() refuses dirty trees above, so the
        # SHA binding is only ever minted from a clean checkout.
        "git_tree_clean": True,
        "package_verification": {
            "ok": True,
            "disclaimer": verification.get("disclaimer", ""),
        },
        "artifacts": artifacts,
        "eval_reports": eval_reports,
        "helm_chart_version": chart_version,
        "container_image_tags": list(args.image_tag),
        "unsigned": True,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"release manifest: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
