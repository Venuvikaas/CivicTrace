"""Pinned offline GPU benchmark of canonical@v1 dev; never activates runtime models.

Run in a dedicated Python process/environment. No downloads or held-out mode.
The Python socket guard is diagnostic defense, not OS network containment.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import ipaddress
import json
import math
import os
import runpy
import socket
import subprocess
import sys
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "evals/local_models/qwen3-0.6b.json"


def verify_snapshot(cache: Path, model: Mapping[str, Any]) -> Path:
    """Require the complete recorded snapshot, including data templates."""
    cache = cache.resolve(strict=True)
    snapshot = cache / ("models--" + model["model"].replace("/", "--"))
    snapshot = (snapshot / "snapshots" / model["revision"]).resolve(strict=True)
    if not snapshot.is_relative_to(cache):
        raise ValueError("snapshot escapes the explicit cache")
    expected: set[str] = set()
    for item in model["files"]:
        name = item["file"]
        relative = PurePosixPath(name)
        if relative.is_absolute() or ".." in relative.parts or "\\" in name or name in expected:
            raise ValueError("unsafe or duplicate snapshot file")
        expected.add(name)
        path = (snapshot / name).resolve(strict=True)
        if not path.is_relative_to(cache) or not path.is_file():
            raise ValueError("snapshot file escapes cache")
        with path.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        if path.stat().st_size != item["bytes"] or digest != item["sha256"]:
            raise ValueError(f"snapshot hash/size mismatch: {name}")
    observed = {
        path.relative_to(snapshot).as_posix() for path in snapshot.rglob("*") if path.is_file()
    }
    if observed != expected:
        raise ValueError("snapshot has missing or unrecorded files")
    return snapshot


def benchmark_environment(cache: Path, variant: str, manifest: Mapping[str, Any]) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("CIVICTRACE_")
        and k
        not in {"HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "DATABASE_URL", "REDIS_URL", "AUTH_MODE"}
    }
    env.update(
        {
            "AUTH_MODE": "fake",
            "DATABASE_URL": "sqlite://",
            "CIVICTRACE_ENV": "test",
            "HF_HOME": str(cache.parent),
            "HF_HUB_CACHE": str(cache),
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1",
            "HF_HUB_DISABLE_IMPLICIT_TOKEN": "1",
            "HF_HUB_DISABLE_PROGRESS_BARS": "1",
            "TOKENIZERS_PARALLELISM": "false",
            "OMP_NUM_THREADS": "4",
            "MKL_NUM_THREADS": "4",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    if variant in {"embedding", "both"}:
        model = manifest["models"]["embedding"]
        env.update(
            {
                "CIVICTRACE_EMBEDDING_PROVIDER": "local-sentence-transformers",
                "CIVICTRACE_EMBEDDING_MODEL": model["model"],
                "CIVICTRACE_EMBEDDING_REVISION": model["revision"],
                "CIVICTRACE_EMBEDDING_DIMENSIONS": "1024",
                "CIVICTRACE_EMBEDDING_INSTRUCTION": "retrieve evidence passages",
            }
        )
    if variant == "both":
        model = manifest["models"]["reranker"]
        env.update(
            {
                "CIVICTRACE_RERANKER_PROVIDER": "local-sentence-transformers",
                "CIVICTRACE_RERANKER_MODEL": model["model"],
                "CIVICTRACE_RERANKER_REVISION": model["revision"],
            }
        )
    return env


@contextmanager
def python_loopback_only() -> Iterator[list[str]]:
    """Block external Python socket attempts, permitting TestClient socketpairs."""
    blocked: list[str] = []
    original = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo

    def check(address: Any) -> None:
        if not isinstance(address, tuple):
            return
        host = str(address[0])
        try:
            allowed = ipaddress.ip_address(host).is_loopback
        except ValueError:
            allowed = host.lower() == "localhost"
        if not allowed:
            blocked.append("non_loopback")
            raise OSError("offline benchmark rejects non-loopback network access")

    def connect(sock: Any, address: Any) -> Any:
        check(address)
        return original[0](sock, address)

    def connect_ex(sock: Any, address: Any) -> Any:
        check(address)
        return original[1](sock, address)

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        check((host, 0))
        return original[2](host, *args, **kwargs)

    socket.socket.connect = connect
    socket.socket.connect_ex = connect_ex
    socket.getaddrinfo = getaddrinfo
    try:
        yield blocked
    finally:
        socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo = original


def validate_observation(
    summary: Mapping[str, Any], variant: str, manifest: Mapping[str, Any]
) -> None:
    if summary.get("split") != "dev" or summary.get("dataset") != "canonical@v1":
        raise ValueError("benchmark requires canonical dev observations")
    if summary.get("gates", {}).get("passed") is not True:
        raise ValueError("development gates failed")
    tasks = summary["tasks"]
    for arm, kind in [("semantic", "embedding"), ("rerank", "reranker")]:
        required = variant == "both" or (variant == "embedding" and arm == "semantic")
        if not required:
            continue
        measured = tasks[arm]
        identity, extras = measured["model"], measured["extras"]
        pin = manifest["models"][kind]
        if (
            identity.get("available") is not True
            or identity.get("is_real_model") is not True
            or identity.get("model") != pin["model"]
            or identity.get("model_revision") != pin["revision"]
            or extras.get("skipped")
            or extras.get("arm_unavailable")
            or extras.get("route_errors")
        ):
            raise ValueError(f"{arm} is unavailable, degraded or has the wrong identity")
        metric = measured["metrics"]["recall_at_5"]
        if (
            type(metric.get("n")) is not int
            or metric["n"] <= 0
            or isinstance(metric.get("value"), bool)
            or not math.isfinite(float(metric["value"]))
        ):
            raise ValueError(f"{arm} has no finite nonempty measurement")
        if arm == "rerank" and (
            extras.get("rerank_status") != "applied"
            or extras.get("rerank_applied_queries") != metric["n"]
        ):
            raise ValueError("rerank was not validly applied to every measured query")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cache-dir", type=Path, required=True, help="Explicit HF hub cache")
    ap.add_argument("--report-dir", type=Path, required=True, help="New disposable directory")
    ap.add_argument("--variant", choices=["baseline", "embedding", "both"], required=True)
    ap.add_argument("--unsafe-synthetic-fixtures", action="store_true")
    args = ap.parse_args()
    if not args.unsafe_synthetic_fixtures:
        ap.error("requires explicit --unsafe-synthetic-fixtures; no OS containment is claimed")
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    cache = args.cache_dir.resolve(strict=True)
    output = args.report_dir.resolve()
    if output.exists() or output.is_relative_to(cache) or cache.is_relative_to(output):
        ap.error("report directory must be fresh and separate from the model cache")
    if output.is_relative_to(ROOT):
        ap.error("use disposable reports outside the repository")
    for model in manifest["models"].values():
        verify_snapshot(cache, model)
    versions = {name: importlib.metadata.version(name) for name in manifest["runtime_packages"]}
    if versions != manifest["runtime_packages"]:
        ap.error("runtime package versions differ from the measured profile")
    environment = benchmark_environment(cache, args.variant, manifest)
    os.environ.clear()
    os.environ.update(environment)
    sys.path.insert(0, str(ROOT))
    import torch

    from civictrace.infrastructure.semantic_adapters import _LocalModelRuntime

    if not torch.cuda.is_available() or torch.version.cuda != manifest["cuda"]:
        ap.error("measured CUDA runtime/GPU unavailable; no CPU fallback")
    torch.set_num_threads(4)
    torch.cuda.reset_peak_memory_stats()
    output.mkdir(parents=True, exist_ok=False)
    runtime: dict[str, Any] = {
        "schema": "civictrace-local-model-benchmark-v1",
        "variant": args.variant,
        "packages": versions,
        "cuda": torch.version.cuda,
        "gpu": torch.cuda.get_device_name(),
        "manifest_sha256": hashlib.sha256(MANIFEST.read_bytes()).hexdigest(),
        "benchmark_script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "evaluator_script_sha256": hashlib.sha256(
            (ROOT / "evals/runner.py").read_bytes()
        ).hexdigest(),
        "source_worktree_dirty": bool(
            subprocess.check_output(  # noqa: S603 -- fixed read-only Git command
                ["git", "status", "--porcelain", "--untracked-files=normal"],  # noqa: S607
                cwd=ROOT,
                text=True,
            ).strip()
        ),
        "python_network_guard": "loopback_only_not_os_containment",
        "promoted": False,
    }
    code = 1
    started = time.perf_counter()
    blocked: list[str] = []
    try:
        with python_loopback_only() as blocked:
            sys.argv = [
                "evals/runner.py",
                "--dataset",
                "canonical@v1",
                "--split",
                "dev",
                "--mode",
                "ci",
                "--unsafe-synthetic-fixtures",
                "--report-dir",
                str(output),
            ]
            try:
                runpy.run_path(str(ROOT / "evals/runner.py"), run_name="__main__")
            except SystemExit as exc:
                if exc.code not in (None, 0):
                    raise ValueError("evaluation command failed") from exc
            summaries = list(output.glob("summary_*.json"))
            if len(summaries) != 1:
                raise ValueError("missing or ambiguous benchmark summary")
            summary = json.loads(summaries[0].read_text(encoding="utf-8"))
            validate_observation(summary, args.variant, manifest)
            if blocked:
                raise ValueError("unexpected non-loopback Python network attempt")
            runtime["git_sha"] = summary["git_sha"]
            runtime["blocked_python_network_attempts"] = len(blocked)
            code = 0
    except Exception as exc:  # noqa: BLE001 -- persist failed observations without environment data
        runtime["error_type"] = type(exc).__name__
        print(f"benchmark failed: {type(exc).__name__}", file=sys.stderr)
    finally:
        torch.cuda.synchronize()
        runtime.update(
            {
                "exit_code": code,
                "elapsed_seconds": round(time.perf_counter() - started, 3),
                "blocked_python_network_attempts": len(blocked),
                "peak_cuda_allocated_bytes": torch.cuda.max_memory_allocated(),
                "peak_cuda_reserved_bytes": torch.cuda.max_memory_reserved(),
                "loaded_models": [],
            }
        )
        for key, model in _LocalModelRuntime._cache.items():
            parameter = next(model.parameters())
            runtime["loaded_models"].append(
                {
                    "key": key,
                    "class": type(model).__name__,
                    "device": str(parameter.device),
                    "dtype": str(parameter.dtype),
                    "default_prompt_name": getattr(model, "default_prompt_name", None),
                }
            )
        (output / "runtime.json").write_text(json.dumps(runtime, indent=2) + "\n", encoding="utf-8")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
