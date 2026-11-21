"""Private loopback TLS ingress forwarding only to two owned standalone processes.

The ingress overwrites Host and forwarding headers, models a trusted TLS terminator,
and buffers at most one MiB. It is a test fixture, not a production proxy template.
"""

from __future__ import annotations

import http.client
import json
import ssl
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from scripts.disposable_services import available_port
from tests.test_browser_identity_linux import ROOT, Harness


class PackagedHarness(Harness):
    def __init__(self, path):
        self.ingresses, self.backends = [], {}
        super().__init__(path)

    def spawn(self, i):
        config = json.loads(self.configs[i].read_text())
        if i not in self.backends:
            self.backends[i] = available_port()
            port = self.backends[i]
            canonical = urlsplit(self.origin)

            class Ingress(BaseHTTPRequestHandler):
                def log_message(self, *_args):
                    pass  # No callback query, cookie or Authorization access logging.

                def body(self):
                    if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
                        chunks, size = [], 0
                        while True:
                            count = int(self.rfile.readline(64).split(b";", 1)[0], 16)
                            if not count:
                                if self.rfile.readline(2) != b"\r\n":
                                    raise ValueError("Fixture chunk framing")
                                return b"".join(chunks)
                            size += count
                            if size > 1048576:
                                raise ValueError("Fixture body limit")
                            chunks.append(self.rfile.read(count))
                            if self.rfile.read(2) != b"\r\n":
                                raise ValueError("Fixture chunk framing")
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 0 <= length <= 1048576:
                        raise ValueError("Fixture body limit")
                    return self.rfile.read(length)

                def forward(self):
                    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                    try:
                        body = self.body()
                        headers = {
                            k: v
                            for k, v in self.headers.items()
                            if k.lower()
                            not in {
                                "host",
                                "connection",
                                "content-length",
                                "transfer-encoding",
                                "x-forwarded-host",
                                "x-forwarded-proto",
                                "x-forwarded-port",
                                "forwarded",
                            }
                        }
                        headers.update(
                            {
                                "Host": canonical.netloc,
                                "X-Forwarded-Host": canonical.netloc,
                                "X-Forwarded-Proto": "https",
                                "X-Forwarded-Port": str(canonical.port),
                                "Connection": "close",
                            }
                        )
                        connection.request(self.command, self.path, body, headers)
                        response = connection.getresponse()
                        payload = response.read()
                        self.send_response(response.status)
                        for key, value in response.getheaders():
                            if key.lower() not in {
                                "connection",
                                "content-length",
                                "transfer-encoding",
                            }:
                                self.send_header(key, value)
                        self.send_header("Content-Length", str(len(payload)))
                        self.end_headers()
                        self.wfile.write(payload)
                    except ValueError:
                        self.send_error(400)
                    except OSError:
                        self.send_error(503)
                    finally:
                        connection.close()

                do_GET = forward  # noqa:N815 -- stdlib handler contract
                do_HEAD = forward
                do_POST = forward
                do_PUT = forward
                do_PATCH = forward
                do_DELETE = forward
                do_OPTIONS = forward

            proxy = ThreadingHTTPServer(("127.0.0.1", self.ports[i]), Ingress)
            proxy.daemon_threads = True
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(config["cert"], config["key"])
            proxy.socket = context.wrap_socket(proxy.socket, server_side=True)
            thread = threading.Thread(target=proxy.serve_forever, daemon=True)
            thread.start()
            self.ingresses.append((proxy, thread))
        environment = {
            **self.environment,
            **config["env"],
            "HOSTNAME": "127.0.0.1",
            "PORT": str(self.backends[i]),
            "NEXT_TELEMETRY_DISABLED": "1",
        }
        return self.start_backend(i, environment)

    def start_backend(self, i, environment):
        return subprocess.Popen(  # noqa:S603 -- fixed standalone artifact and private fixture env
            [self.node, str(ROOT / "apps/web/.next/standalone/start.cjs")],
            env=environment,
            stdout=self.logs[i],
            stderr=self.logs[i],
            stdin=subprocess.DEVNULL,
        )

    def wait_ready(self, i):
        deadline = time.monotonic() + 20
        while True:
            assert self.workers[i].poll() is None, "Packaged Next process exited before readiness"
            try:
                if self.request(i, "/login").status == 200:
                    return
            except OSError:
                pass
            assert time.monotonic() < deadline, "Packaged Next readiness timeout"
            time.sleep(0.1)

    def stop(self):
        for proxy, thread in self.ingresses:
            proxy.shutdown()
            proxy.server_close()
            thread.join(timeout=3)
        self.ingresses = []
        super().stop()
