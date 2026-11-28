"""Trusted supervisor for ADR027. Only rootless local Linux Podman is strict.

No host mounts: authorized bytes enter over stdin, bounded JSON leaves stdout.
The runtime/control process is trusted; its socket/configuration never enters the
container. Windows native execution is explicitly unsafe and fixture-pinned only.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO
from uuid import uuid4

from civictrace.infrastructure.processing_contract import (
    MAX_INPUT,
    MAX_REQUEST,
    MAX_RESULT,
    MAX_STDERR,
    Binding,
    BoundaryError,
    Request,
    Response,
    encode,
    validate_response,
)

WALL_SECONDS = 20
MEMORY_BYTES = 512 * 1024 * 1024
PIDS = 32
SCRATCH_BYTES = 64 * 1024 * 1024
ENTRY = "/opt/processor/civictrace/infrastructure/processor_worker.py"
UNSAFE_ACK = "I_ACCEPT_UNCONFINED_SYNTHETIC_FIXTURES_ONLY"


@dataclass(frozen=True)
class ExecutionFacts:
    backend: str
    image: str
    wall_ms: int
    output_bytes: int


def make_request(
    operation: str,
    content: bytes,
    mime: str,
    *,
    job_id: str = "",
    run_id: str = "",
    workspace_id: str = "",
    case_id: str = "",
    source_version_id: str = "",
) -> Request:
    import base64

    if type(content) is not bytes or len(content) > MAX_INPUT:
        raise BoundaryError("sandbox_input_limit")
    return Request.model_validate(
        {
            "operation": operation,
            "mime": mime,
            "content": base64.b64encode(content).decode(),
            "binding": Binding(
                job_id=job_id or str(uuid4()),
                run_id=run_id or str(uuid4()),
                workspace_id=workspace_id,
                case_id=case_id,
                source_version_id=source_version_id,
                input_sha256=hashlib.sha256(content).hexdigest(),
                nonce=str(uuid4()),
            ),
        }
    )


def _environment(*, engine: bool = False) -> dict[str, str]:
    result = {"LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
    if engine:
        # Needed by rootless local Podman/conmon. Never passed into the container.
        result["PATH"] = "/usr/bin:/bin"
        for name in ("HOME", "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME"):
            if os.environ.get(name):
                result[name] = os.environ[name]
    elif os.name == "nt":
        for name in ("SystemRoot", "WINDIR"):
            if os.environ.get(name):
                result[name] = os.environ[name]
    return result


def fixture_allowed(digest: str) -> bool:
    try:
        allowed = json.loads(os.environ.get("CIVICTRACE_PROCESSING_FIXTURE_SHA256", "[]"))
        return (
            isinstance(allowed, list)
            and len(allowed) <= 1000
            and all(isinstance(x, str) and re.fullmatch("[a-f0-9]{64}", x) for x in allowed)
            and digest in allowed
        )
    except (ValueError, RecursionError):
        return False


def profile(request: Request) -> str:
    selected = os.environ.get("CIVICTRACE_PROCESSING_ISOLATION", "strict")
    if selected == "strict":
        if sys.platform != "linux" or not shutil.which("podman"):
            raise BoundaryError("sandbox_unavailable")
        return selected
    if selected != "unsafe-synthetic":
        raise BoundaryError("sandbox_configuration_invalid")
    if (
        os.environ.get("CIVICTRACE_ENV") not in {"test", "development"}
        or os.environ.get("CIVICTRACE_UNSAFE_PROCESSING_ACK") != UNSAFE_ACK
        or request.operation == "probe"
        or not fixture_allowed(request.binding.input_sha256)
    ):
        raise BoundaryError("unsafe_processing_denied")
    return selected


def _control(engine: str, arguments: list[str], *, json_result: bool = True) -> Any:
    try:
        result = subprocess.run(  # noqa:S603 -- trusted local runtime; fixed argument array
            [engine, "--remote=false", *arguments],
            env=_environment(engine=True),
            capture_output=True,
            timeout=5,
            check=False,
            close_fds=True,
        )
        if result.returncode or len(result.stdout) > 1024 * 1024:
            raise BoundaryError("sandbox_runtime_failed")
        return json.loads(result.stdout) if json_result and result.stdout.strip() else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise BoundaryError("sandbox_runtime_failed") from None


def _preflight() -> tuple[str, str]:
    engine = shutil.which("podman")
    image = os.environ.get("CIVICTRACE_PROCESSING_IMAGE", "")
    if sys.platform != "linux" or not engine:
        raise BoundaryError("sandbox_unavailable")
    if not re.fullmatch("sha256:[a-f0-9]{64}", image):
        raise BoundaryError("sandbox_image_required")
    info = _control(engine, ["info", "--format=json"])
    try:
        host = info["host"]
        if (
            host["security"]["rootless"] is not True
            or host["security"]["seccompEnabled"] is not True
            or host["cgroupVersion"] != "v2"
        ):
            raise BoundaryError("sandbox_host_unsupported")
        inspected = _control(engine, ["image", "inspect", image.removeprefix("sha256:")])[0]
        if "sha256:" + inspected["Id"].removeprefix("sha256:") != image:
            raise BoundaryError("sandbox_image_required")
        if inspected["Config"].get("Volumes"):
            raise BoundaryError("sandbox_restrictions_missing")
        # Refuse baked-in app credentials/config, including arbitrary image ENV.
        allowed = {
            "PATH",
            "LANG",
            "LC_ALL",
            "HOME",
            "PYTHON_VERSION",
            "PYTHON_SHA256",
            "PYTHONUNBUFFERED",
            "PYTHONDONTWRITEBYTECODE",
            "GPG_KEY",
        }
        if any(
            value.split("=", 1)[0] not in allowed for value in inspected["Config"].get("Env", [])
        ):
            raise BoundaryError("sandbox_image_environment")
    except (KeyError, IndexError, TypeError):
        raise BoundaryError("sandbox_host_unsupported") from None
    return engine, image


def container_arguments(name: str, image: str) -> list[str]:
    """No caller-controlled flags, paths, mounts, commands, environment or tags."""
    return [
        "create",
        "--pull=never",
        "--name",
        name,
        "--interactive",
        "--log-driver=none",
        "--http-proxy=false",
        "--unsetenv-all",
        # Podman rejects DNS options with network=none; the private namespace has no egress.
        "--network=none",
        "--hostname=civictrace-processor",
        "--read-only",
        "--read-only-tmpfs=false",
        "--user=65532:65532",
        "--userns=auto:size=65536",
        "--pid=private",
        "--ipc=private",
        "--uts=private",
        "--cgroupns=private",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        f"--pids-limit={PIDS}",
        f"--memory={MEMORY_BYTES}",
        f"--memory-swap={MEMORY_BYTES}",
        "--cpu-period=100000",
        "--cpu-quota=100000",
        "--ulimit=nofile=64:64",
        "--ulimit=core=0:0",
        f"--ulimit=fsize={MAX_RESULT}:{MAX_RESULT}",
        f"--tmpfs=/tmp:rw,noexec,nosuid,nodev,size={SCRATCH_BYTES},mode=1777",
        "--env=LANG=C.UTF-8",
        "--env=LC_ALL=C.UTF-8",
        "--env=HOME=/tmp",
        "--entrypoint=/usr/local/bin/python",
        image.removeprefix("sha256:"),
        "-I",
        ENTRY,
        "--strict",
    ]


def _inspect_created(engine: str, name: str) -> None:
    try:
        item = _control(engine, ["inspect", name])[0]
        host, config = item["HostConfig"], item["Config"]
        if (
            host["Privileged"]
            or not host["ReadonlyRootfs"]
            or host["NetworkMode"] != "none"
            or host["PidMode"] == "host"
            or host["IpcMode"] == "host"
            or host["Memory"] != MEMORY_BYTES
            or host["MemorySwap"] != MEMORY_BYTES
            or host["PidsLimit"] != PIDS
            or host["CpuPeriod"] != 100000
            or host["CpuQuota"] != 100000
            or config["User"] != "65532:65532"
            or not any("no-new-privileges" in s for s in host["SecurityOpt"])
            or any(m.get("Type") in {"bind", "volume"} for m in item.get("Mounts", []))
            or any(
                e.split("=", 1)[0]
                not in {"LANG", "LC_ALL", "HOME", "container", "PATH", "HOSTNAME", "TERM"}
                for e in config.get("Env", [])
            )
        ):
            raise BoundaryError("sandbox_restrictions_missing")
    except (KeyError, IndexError, TypeError):
        raise BoundaryError("sandbox_restrictions_missing") from None


def _bounded_process(
    argv: list[str],
    data: bytes,
    env: dict[str, str],
    cwd: str,
    terminate: Callable[[], None],
    cancel: Callable[[], bool] | None,
    timeout: float,
    max_output_bytes: int = MAX_RESULT,
) -> bytes:
    try:
        process = subprocess.Popen(  # noqa:S603 -- fixed supervisor/entry argv, never a shell
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            env=env,
            close_fds=True,
            shell=False,
            start_new_session=os.name == "posix",
        )
    except OSError:
        raise BoundaryError("sandbox_runtime_failed") from None
    output = bytearray()
    failed = threading.Event()
    overflow = threading.Event()

    def read(pipe: BinaryIO, limit: int, retain: bool) -> None:
        size = 0
        try:
            while chunk := pipe.read(65536):
                size += len(chunk)
                if size > limit:
                    overflow.set()
                    return
                if retain:
                    output.extend(chunk)
        except OSError:
            failed.set()
        finally:
            pipe.close()

    def write(pipe: BinaryIO) -> None:
        try:
            pipe.write(data)
            pipe.flush()
        except OSError:
            pass
        finally:
            pipe.close()

    assert process.stdin and process.stdout and process.stderr  # noqa:S101
    threads = [
        threading.Thread(target=write, args=(process.stdin,), daemon=True),
        threading.Thread(target=read, args=(process.stdout, max_output_bytes, True), daemon=True),
        threading.Thread(target=read, args=(process.stderr, MAX_STDERR, False), daemon=True),
    ]
    started = time.monotonic()
    error: str | None = None
    try:
        for thread in threads:
            thread.start()
        while process.poll() is None:
            if overflow.is_set():
                error = "sandbox_output_limit"
            elif time.monotonic() - started >= timeout:
                error = "sandbox_timeout"
            elif cancel and cancel():
                error = "sandbox_cancelled"
            if error:
                break
            time.sleep(0.025)
    finally:
        # Strict termination destroys the entire container/cgroup, not just CLI PID.
        try:
            terminate()
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)
            for thread in threads:
                thread.join(timeout=2)
    if error:
        raise BoundaryError(error)
    if overflow.is_set():
        raise BoundaryError("sandbox_output_limit")
    if failed.is_set() or process.returncode or any(t.is_alive() for t in threads):
        raise BoundaryError("sandbox_failed")
    return bytes(output)


def invoke(
    request: Request,
    *,
    cancel: Callable[[], bool] | None = None,
    timeout: float = WALL_SECONDS,
    max_output_bytes: int = MAX_RESULT,
) -> tuple[Response, ExecutionFacts]:
    request.input_bytes()  # Bound size/hash before any complex parser or runtime.
    data = encode(request)
    if len(data) > MAX_REQUEST:
        raise BoundaryError("sandbox_input_limit")
    selected = profile(request)
    started = time.monotonic()
    if selected == "strict":
        engine, image = _preflight()
        name = "ct-parser-" + uuid4().hex
        # Trusted runtime command output is also bounded by _control.
        created = False

        def remove() -> None:
            if created:
                _control(engine, ["rm", "--force", "--ignore", "--time=0", name], json_result=False)

        try:
            created = True
            _control(engine, container_arguments(name, image), json_result=False)
            _inspect_created(engine, name)
            raw = _bounded_process(
                [engine, "--remote=false", "start", "--attach", "--interactive", name],
                data,
                _environment(engine=True),
                "/",
                remove,
                cancel,
                timeout,
                min(MAX_RESULT, max_output_bytes),
            )
            created = False  # _bounded_process removed it even on normal exit.
        finally:
            remove()
    else:
        image = "UNCONFINED-SYNTHETIC-ONLY"
        worker = Path(__file__).resolve().with_name("processor_worker.py")
        with tempfile.TemporaryDirectory(prefix="ct-unsafe-synthetic-") as directory:
            raw = _bounded_process(
                [sys.executable, "-I", "-B", str(worker), "--unsafe-synthetic"],
                data,
                _environment(),
                directory,
                lambda: None,
                cancel,
                timeout,
                min(MAX_RESULT, max_output_bytes),
            )
    return validate_response(raw, request), ExecutionFacts(
        selected, image, int((time.monotonic() - started) * 1000), len(raw)
    )


def isolated_inflate(content: bytes) -> bytes:
    """A decoder port for bounded v2 ZIP members; no verdict/trust comes from it."""
    import base64

    from pydantic import ValidationError

    from civictrace.infrastructure.processing_contract import Closed

    class Inflated(Closed):
        data: str

    response, _ = invoke(make_request("inflate", content, "application/octet-stream"))
    try:
        result = base64.b64decode(Inflated.model_validate(response.payload).data, validate=True)
        if len(result) > 8 * 1024 * 1024:
            raise ValueError
        return result
    except (ValueError, ValidationError):
        raise BoundaryError("sandbox_output_invalid") from None


def package_inflate(content: bytes) -> bytes:
    """Pure-verifier decoder port: no application/DB imports or trust verdicts."""
    try:
        return isolated_inflate(content)
    except BoundaryError as error:
        code = (
            error.code
            if error.code
            in {
                "zip_compression_tail",
                "zip_compression_stream",
                "zip_stream_limit",
            }
            else "zip_processing_required"
        )
        raise ValueError(code) from None
