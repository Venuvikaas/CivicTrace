from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.error import URLError

import local_dev
from investigation_demo import Demo, load_fixture, pdf_bytes

API = "http://127.0.0.1:8000/api/v1"
WEB = "http://127.0.0.1:3000"


def wait_ready(case_id: str, workspace_id: str, child: subprocess.Popen[bytes]) -> None:
    url = f"{WEB}/api/v1/cases/{case_id}?workspace_id={workspace_id}"
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline and child.poll() is None:
        try:
            status, body = local_dev.http_json("GET", url)
            if (
                status == 200
                and isinstance(body, dict)
                and body.get("id") == case_id
                and body.get("workspace_id", workspace_id) == workspace_id
                and child.poll() is None
            ):
                return
        except (URLError, local_dev.LocalDevError):
            pass
        time.sleep(0.5)
    raise local_dev.LocalDevError(f"Service failed readiness at {url}. Check the session logs.")


def stop(child: subprocess.Popen[bytes]) -> None:
    if os.name == "nt":
        if child.poll() is None:
            subprocess.run(  # noqa: S603, S607 -- only the owned child process tree
                [
                    str(Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe"),
                    "/PID",
                    str(child.pid),
                    "/T",
                    "/F",
                ],
                stdout=subprocess.DEVNULL,
                check=False,
            )
    else:
        try:
            os.killpg(child.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    if os.name != "nt":
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            child.poll()
            try:
                os.killpg(child.pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.1)
        else:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    try:
        child.wait(timeout=10)
    except subprocess.TimeoutExpired:
        if os.name != "nt":
            os.killpg(child.pid, signal.SIGKILL)
        else:
            child.kill()
        child.wait()


def main() -> int:
    parser = argparse.ArgumentParser(description="Start a separate synthetic CivicTrace demo.")
    parser.add_argument("--processing", choices=("strict", "synthetic"), default="strict")
    parser.add_argument(
        "--check-processing", action="store_true", help="Check strict Linux setup without launching"
    )
    parser.add_argument(
        "--local-summary-dir", type=Path, help="Directory of verified Qwen artifacts"
    )
    args = parser.parse_args()
    if args.check_processing and args.processing != "strict":
        parser.error("--check-processing checks the strict profile")
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    children: list[subprocess.Popen[bytes]] = []
    server = None
    api_thread = None
    listener = socket.socket()
    try:
        from civictrace.infrastructure import processing_runner

        image = ""
        if args.processing == "strict":
            try:
                _, image = processing_runner._preflight()
            except processing_runner.BoundaryError as exc:
                raise local_dev.LocalDevError(
                    f"Strict processing check failed ({exc}). "
                    "See docs/runbooks/processing-isolation.md for rootless Podman and the "
                    "immutable CIVICTRACE_PROCESSING_IMAGE setup. The bundled demo also "
                    "supports --processing synthetic for its generated fixtures."
                ) from exc
        if args.check_processing:
            print(f"Strict processing prerequisites passed for {image}.")
            return 0
        node = local_dev.web_check()
        if os.name == "nt":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 8000))
        listener.listen()
        local_dev.require_free_port(3000)
        local_dev.LOCAL.mkdir(parents=True, exist_ok=True)
        session = Path(tempfile.mkdtemp(prefix="guided-demo-", dir=local_dev.LOCAL))
        print(f"Demo files and logs: {session}", flush=True)
        fixtures = {doc["alias"]: pdf_bytes(doc) for doc in load_fixture()["documents"]}
        processing = "strict" if args.processing == "strict" else "unsafe-synthetic"
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.upper().startswith(("CIVICTRACE_", "AUTH_", "OIDC_", "NEXT_PUBLIC_", "AWS_"))
            and key.upper() not in ("DATABASE_URL", "REDIS_URL", "S3_ENDPOINT_URL", "PYTHONPATH")
        }
        env.update(
            DATABASE_URL=f"sqlite:///{(session / 'demo.db').as_posix()}",
            CIVICTRACE_STORE="filesystem",
            CIVICTRACE_STORE_PATH=str(session / "store"),
            CIVICTRACE_ENV="development",
            CIVICTRACE_OCR="heuristic",
            AUTH_MODE="fake",
            CIVICTRACE_BROWSER_AUTH="disabled",
            CIVICTRACE_PROCESSING_ISOLATION=processing,
            CIVICTRACE_PROCESSING_IMAGE=image if processing == "strict" else "",
            NEXT_PUBLIC_API_BASE_URL=API,
            CIVICTRACE_API_BASE_URL=API,
        )
        if args.local_summary_dir is not None:
            env["CIVICTRACE_LOCAL_SUMMARY_DIR"] = str(args.local_summary_dir.resolve())
        if args.processing == "synthetic":
            env.update(
                CIVICTRACE_UNSAFE_PROCESSING_ACK=processing_runner.UNSAFE_ACK,
                CIVICTRACE_PROCESSING_FIXTURE_SHA256=json.dumps(
                    [hashlib.sha256(data).hexdigest() for data in fixtures.values()]
                ),
            )
        empty = session / "empty.env"
        empty.touch()
        launcher = str(local_dev.ROOT / "scripts/local_dev.py")
        subprocess.run(  # noqa: S603 -- fixed project-local bootstrap
            [sys.executable, launcher, "init-db", "--env-file", str(empty)],
            cwd=local_dev.ROOT,
            env=env,
            check=True,
        )

        def start(command: list[str], cwd: Path, label: str) -> subprocess.Popen[bytes]:
            with (session / f"{label}.log").open("wb") as log:
                child = subprocess.Popen(  # noqa: S603 -- fixed project-local commands
                    command,
                    cwd=cwd,
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=os.name != "nt",
                    creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
                )
            children.append(child)
            return child

        import uvicorn

        os.environ.clear()
        os.environ.update(env)
        server = uvicorn.Server(
            uvicorn.Config("apps.api.main:app", host="127.0.0.1", port=8000, log_level="warning")
        )
        api_thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]})
        api_thread.start()
        deadline = time.monotonic() + 90
        while not server.started and api_thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.1)
        if not server.started:
            raise local_dev.LocalDevError("The owned API did not start.")
        demo = Demo(API, session / "state.json")
        try:
            demo.populate(output_dir=session / "documents", fixture_bytes=fixtures)
            workspace = demo.state["workspace_id"]
            case = demo.state["case_id"]
        finally:
            demo.client.close()
        env["NEXT_PUBLIC_CIVICTRACE_WORKSPACE_ID"] = workspace
        web = start(
            [
                node,
                str(local_dev.WEB / "node_modules/next/dist/bin/next"),
                "dev",
                "--webpack",
                "--hostname",
                "127.0.0.1",
                "--port",
                "3000",
            ],
            local_dev.WEB,
            "web",
        )
        wait_ready(case, workspace, web)
        print(f"Demo ready: {WEB}/cases/{case}", flush=True)
        print(f"Workspace: {workspace}", flush=True)
        from civictrace.infrastructure.ai_local import readiness

        summary = readiness()
        ai = (
            f"local summaries available ({summary['model']})"
            if summary["ready"]
            else "simulated demo proposals"
        )
        if args.local_summary_dir is not None and not summary["ready"]:
            ai = f"local summary unavailable ({summary['reason']})"
        print(f"Processing: {processing} via the local API job runner. AI: {ai}.")
        print("Press Ctrl+C to stop the demo.", flush=True)
        while api_thread.is_alive() and all(child.poll() is None for child in children):
            time.sleep(0.5)
        raise local_dev.LocalDevError("A demo service stopped. Check the session logs.")
    except KeyboardInterrupt:
        return 0
    except (local_dev.LocalDevError, OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"[guided-demo] {exc}", file=sys.stderr)
        return 1
    finally:
        try:
            for child in reversed(children):
                stop(child)
        finally:
            if server is not None:
                server.should_exit = True
            if api_thread is not None:
                api_thread.join()
            listener.close()


if __name__ == "__main__":
    raise SystemExit(main())
