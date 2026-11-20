"""Reviewed operator setup for test-only compromised processor images."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from civictrace.infrastructure.processing_runner import (  # noqa:E402
    _environment,
    _preflight,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work-dir", type=Path, required=True)
    args = parser.parse_args()
    engine, base = _preflight()
    fixture = Path(__file__).resolve().parent
    images = {}
    for attack in ("malformed", "foreign_binding", "authority"):
        context = args.work_dir / attack
        context.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(
            ROOT / "civictrace/infrastructure/processor_worker.py", context / "guard_worker.py"
        )
        shutil.copyfile(fixture / "adversarial_worker.py", context / "adversarial_worker.py")
        (context / "attack.json").write_text(json.dumps(attack), encoding="utf-8")
        tag = "localhost/civictrace-output-adversary:" + attack
        subprocess.run(  # noqa:S603 -- fixed local build, pinned reviewed base, never job input
            [
                engine,
                "--remote=false",
                "build",
                "--pull=never",
                "--network=none",
                "--file",
                str(fixture / "Containerfile"),
                "--build-arg",
                "PROCESSOR_IMAGE=" + base.removeprefix("sha256:"),
                "--tag",
                tag,
                str(context),
            ],
            env=_environment(engine=True),
            stdout=sys.stderr,
            stderr=sys.stderr,
            timeout=180,
            check=True,
        )
        inspected = json.loads(
            subprocess.check_output(  # noqa:S603 -- fixed local image inspection
                [engine, "--remote=false", "image", "inspect", tag],
                env=_environment(engine=True),
                timeout=5,
            )
        )
        images[attack] = "sha256:" + inspected[0]["Id"].removeprefix("sha256:")
    print(json.dumps(images))


if __name__ == "__main__":
    main()
