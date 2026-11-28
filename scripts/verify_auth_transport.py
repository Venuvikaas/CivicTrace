"""Exercise the built production Next API transport against a controlled loopback upstream.

Uses installed dependencies and free ports 3000/8000. No database, real issuer,
production credential or external service is accessed. This is not an SSO test.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.secure_export_browser import TEMP_PARENT, launch_helpers  # noqa: E402


def main() -> int:
    helpers = launch_helpers()
    helpers.require_free_ports()
    node = shutil.which("node")
    web = ROOT / "apps/web"
    cli = web / "node_modules/next/dist/bin/next"
    if not node or not cli.is_file() or not (web / ".next/BUILD_ID").is_file():
        raise RuntimeError("An existing production build and installed Next are required")
    if not TEMP_PARENT.is_dir():
        raise RuntimeError("Approved temporary parent is required")
    run = Path(tempfile.mkdtemp(prefix="auth-transport-", dir=TEMP_PARENT)).resolve()
    seen: list[dict[str, str]] = []
    payload = bytes(range(256)) * 257  # Fixed synthetic binary; no case data.
    compressed = gzip.compress(payload, mtime=0)

    class Upstream(BaseHTTPRequestHandler):
        def log_message(self, format: str, *arguments: Any) -> None:
            pass

        def do_GET(self) -> None:
            seen.append(dict(self.headers.items()))
            if self.path == "/api/v1/transport/binary":
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Content-Length", str(len(compressed)))
                self.send_header("Content-Disposition", 'attachment; filename="synthetic.bin"')
                self.send_header("Set-Cookie", "synthetic-upstream-cookie=discard; HttpOnly")
                self.end_headers()
                for offset in range(0, len(compressed), 64):
                    self.wfile.write(compressed[offset : offset + 64])
                return
            denied = self.path == "/api/v1/transport/denied"
            body = json.dumps({"code": "denied"} if denied else {"ok": True}).encode()
            self.send_response(403 if denied else 200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            self.connection.settimeout(5)
            body = bytearray()
            if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
                while True:
                    length = int(self.rfile.readline(100).split(b";", 1)[0], 16)
                    assert 0 <= length <= len(payload) - len(body)
                    if length == 0:
                        assert self.rfile.readline(2) == b"\r\n"
                        break
                    chunk = self.rfile.read(length)
                    assert len(chunk) == length
                    body.extend(chunk)
                    assert self.rfile.read(2) == b"\r\n"
            else:
                length = int(self.headers.get("Content-Length", "0"))
                assert 0 <= length <= len(payload)
                body.extend(self.rfile.read(length))
            assert bytes(body) == payload
            response = json.dumps({"sha256": hashlib.sha256(body).hexdigest()}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

    upstream = ThreadingHTTPServer(("127.0.0.1", 8000), Upstream)
    thread = threading.Thread(target=upstream.serve_forever, daemon=True)
    thread.start()
    environment = os.environ.copy()
    environment.pop("CIVICTRACE_EXPORT_PRIVATE_KEY", None)
    environment.update(
        NODE_ENV="production",
        NEXT_TELEMETRY_DISABLED="1",
        HOSTNAME="127.0.0.1",
        PORT="3000",
        CIVICTRACE_BROWSER_AUTH="disabled",
        CIVICTRACE_API_BASE_URL="http://127.0.0.1:8000/api/v1",
        NEXT_PUBLIC_API_BASE_URL="http://127.0.0.1:8000/api/v1",
    )
    report: dict[str, Any] = {"mode": "production-transport/local-upstream", "checks": []}
    process = None
    try:
        with (run / "next.log").open("xb") as output:
            packaged = web / ".next/standalone/start.cjs"
            command = (
                [node, str(packaged)]
                if packaged.is_file()
                else [node, str(cli), "start", "--hostname", "127.0.0.1", "--port", "3000"]
            )
            process = subprocess.Popen(  # noqa: S603 -- fixed installed or packaged Next command
                command,
                cwd=web,
                env=environment,
                stdout=output,
                stderr=subprocess.STDOUT,
                start_new_session=os.name != "nt",
            )
            helpers.wait_ready("http://127.0.0.1:3000/", process)
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

            def get(path: str, headers: dict[str, str]) -> tuple[int, bytes, Any]:
                request = urllib.request.Request(
                    "http://127.0.0.1:3000/api/v1/transport/" + path, headers=headers
                )
                try:
                    response = opener.open(request, timeout=15)  # noqa: S310 -- fixed loopback URL
                except urllib.error.HTTPError as error:
                    response = error
                with response:
                    return response.status, response.read(4096), response.headers

            status, body, headers = get(
                "headers",
                {
                    "X-Test-Subject": "synthetic-admin",
                    "X-Test-Issuer": "synthetic-dev",
                    "Authorization": "Bearer fake:synthetic:admin",
                },
            )
            report["first_status"] = status
            report["upstream_request_count"] = len(seen)
            report["cache_control"] = headers.get("Cache-Control")
            assert status == 200 and json.loads(body)["ok"]
            forwarded = {name.lower(): value for name, value in seen[-1].items()}
            report["forwarded_header_names"] = sorted(forwarded)
            assert not {"x-test-subject", "x-test-issuer", "authorization"}.intersection(forwarded)
            assert headers["Cache-Control"] == "private, no-store"
            report["checks"].append("development_identity_and_fake_bearer_removed")
            status, _, _ = get("headers", {"Authorization": "Bearer synthetic-transport-fixture"})
            assert status == 200
            assert {name.lower(): value for name, value in seen[-1].items()}[
                "authorization"
            ] == "Bearer synthetic-transport-fixture"
            report["checks"].append("bearer_transport_preserved_without_granting_identity")
            status, body, _ = get("denied", {})
            assert status == 403 and json.loads(body) == {"code": "denied"}
            assert len(seen) == 3
            report["checks"].append("upstream_access_denial_preserved")
            # Fetch decompresses upstream bytes; stale framing and cookies must not escape.
            # Fixed loopback-only synthetic transport fixture; no external service.
            # nosemgrep: insecure-request-object
            download = urllib.request.Request("http://127.0.0.1:3000/api/v1/transport/binary")
            with opener.open(download, timeout=15) as response:  # noqa: S310 -- loopback
                assert response.read(len(payload) + 1) == payload
                assert response.headers.get("Content-Encoding") is None
                assert response.headers.get("Content-Length") in (None, str(len(payload)))
                assert response.headers.get("Set-Cookie") is None
                assert (
                    response.headers["Content-Disposition"]
                    == 'attachment; filename="synthetic.bin"'
                )
                assert response.headers["Cache-Control"] == "private, no-store"
            report["checks"].append("compressed_binary_stream_and_safe_response_headers")
            # Fixed loopback-only synthetic transport fixture; no external service.
            # nosemgrep: insecure-request-object
            upload = urllib.request.Request(
                "http://127.0.0.1:3000/api/v1/transport/upload",
                data=payload,
                headers={"Content-Type": "application/octet-stream"},
                method="POST",
            )
            with opener.open(upload, timeout=15) as response:  # noqa: S310 -- loopback
                assert json.loads(response.read(4096)) == {
                    "sha256": hashlib.sha256(payload).hexdigest()
                }
            report["checks"].append("binary_upload_stream_preserved")
            report["passed"] = True
    except Exception as error:
        report.update(passed=False, error_type=type(error).__name__)
    finally:
        if process is not None:
            helpers.stop_tree(process)
        upstream.shutdown()
        upstream.server_close()
        thread.join(timeout=3)
        helpers.require_free_ports()
        report["owned_services_stopped"] = True
        (run / "results.json").write_text(json.dumps(report, indent=2), encoding="utf8")
        print(json.dumps({"evidence_directory": str(run), **report}, indent=2))
    return 0 if report.get("passed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
