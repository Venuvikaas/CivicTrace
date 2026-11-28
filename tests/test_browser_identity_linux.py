"""Actual HTTPS protocol fixture, two Node auth processes and owned TLS Redis.

The issuer/API are controlled synthetic protocol servers, not a registered IdP or
the CivicTrace PostgreSQL API. The Node adapter uses the actual browser handlers,
OIDC SDK, JWT verification, encrypted store and API proxy without transport stubs.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import http.client
import json
import os
import secrets
import shutil
import socket
import ssl
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote_plus, urlencode, urlsplit, urlunsplit

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from redis import Redis
from redis.exceptions import AuthenticationError, NoPermissionError

from scripts.disposable_browser_identity import action, admin, load
from scripts.disposable_services import available_port, private_json

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not os.environ.get("CIVICTRACE_BROWSER_FIXTURE_STATE"),
        reason="Use verify_browser_identity.py with an explicit owned Linux TLS fixture",
    ),
]
ROOT = Path(__file__).resolve().parents[1]


@dataclass
class Reply:
    status: int
    headers: list[tuple[str, str]]
    body: bytes

    def header(self, key):
        return next((v for k, v in self.headers if k.lower() == key.lower()), "")

    def cookies(self):
        return "; ".join(
            v.split(";", 1)[0]
            for k, v in self.headers
            if k.lower() == "set-cookie" and "Max-Age=0;" not in v
        )


class ProtocolFixture:
    def __init__(self, root, origin, client_secret):
        self.origin, self.client_secret = origin, client_secret
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.rogue = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        self.jwk.update(kid="local-fixture-key", alg="RS256", use="sig")
        self.codes, self.lock = {}, threading.Lock()
        self.exchanges, self.api_calls, self.api_mode = 0, 0, "ok"
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                pass  # Callback queries, authorization and tokens must never enter access logs.

            def body(self):
                if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
                    chunks = []
                    size = 0
                    while True:
                        count = int(self.rfile.readline(64).split(b";", 1)[0], 16)
                        if not count:
                            self.rfile.readline(2)
                            return b"".join(chunks)
                        size += count
                        if size > 1048576:
                            raise ValueError("Fixture body limit")
                        chunks.append(self.rfile.read(count))
                        assert self.rfile.read(2) == b"\r\n"
                length = int(self.headers.get("Content-Length", "0"))
                assert 0 <= length <= 1048576
                return self.rfile.read(length)

            def reply(self, status, body=None, headers=None):
                raw = json.dumps(body if body is not None else {}).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):  # noqa:N802 -- stdlib HTTP handler contract
                parsed = urlsplit(self.path)
                if parsed.path == "/.well-known/openid-configuration":
                    self.reply(
                        200,
                        {
                            "issuer": fixture.issuer,
                            "authorization_endpoint": fixture.issuer + "/authorize",
                            "token_endpoint": fixture.issuer + "/token",
                            "jwks_uri": fixture.issuer + "/jwks",
                            "response_types_supported": ["code"],
                            "subject_types_supported": ["public"],
                            "id_token_signing_alg_values_supported": ["RS256"],
                            "token_endpoint_auth_methods_supported": ["client_secret_basic"],
                            "code_challenge_methods_supported": ["S256"],
                        },
                    )
                elif parsed.path == "/jwks":
                    self.reply(200, {"keys": [fixture.jwk]})
                elif parsed.path == "/authorize":
                    p = parse_qs(parsed.query)
                    required = {
                        "response_type": "code",
                        "client_id": "fixture-web",
                        "redirect_uri": fixture.origin + "/auth/callback",
                        "code_challenge_method": "S256",
                    }
                    if not all(p.get(k) == [v] for k, v in required.items()):
                        return self.reply(400, {"error": "invalid_request"})
                    if not all(
                        len(p.get(k, [])) == 1 for k in ("state", "nonce", "code_challenge")
                    ):
                        return self.reply(400, {"error": "invalid_request"})
                    code = secrets.token_urlsafe(32)
                    with fixture.lock:
                        fixture.codes[code] = (p, time.monotonic() + 30)
                    self.reply(
                        302,
                        headers={
                            "Location": fixture.origin
                            + "/auth/callback?"
                            + urlencode({"code": code, "state": p["state"][0]})
                        },
                    )
                elif parsed.path.startswith("/api/v1/"):
                    self.api()
                else:
                    self.reply(404)

            def do_POST(self):  # noqa:N802
                if urlsplit(self.path).path.startswith("/api/v1/"):
                    return self.api()
                if self.path != "/token":
                    return self.reply(404)
                body = self.body()
                provided = self.headers.get("Authorization", "")
                try:
                    scheme, encoded = provided.split(" ", 1)
                    user, password = base64.b64decode(encoded, validate=True).decode().split(":", 1)
                    valid = (
                        scheme == "Basic"
                        and unquote_plus(user) == "fixture-web"
                        and hmac.compare_digest(unquote_plus(password), fixture.client_secret)
                    )
                except (ValueError, UnicodeError):
                    valid = False
                if not valid:
                    return self.reply(401, {"error": "invalid_client"})
                p = parse_qs(body.decode())
                with fixture.lock:
                    record = fixture.codes.pop(p.get("code", [""])[0], None)
                if not record or record[1] <= time.monotonic():
                    return self.reply(400, {"error": "invalid_grant"})
                auth, _ = record
                challenge = (
                    base64.urlsafe_b64encode(
                        hashlib.sha256(p.get("code_verifier", [""])[0].encode()).digest()
                    )
                    .decode()
                    .rstrip("=")
                )
                if (
                    p.get("grant_type") != ["authorization_code"]
                    or p.get("redirect_uri") != [fixture.origin + "/auth/callback"]
                    or not hmac.compare_digest(challenge, auth["code_challenge"][0])
                ):
                    return self.reply(400, {"error": "invalid_grant"})
                attack = auth.get("fixture_attack", [""])[0]
                now = int(time.time())
                lifetime = 2 if attack == "short" else 120
                identity = {
                    "iss": fixture.issuer,
                    "sub": "fixture-reviewer",
                    "aud": "fixture-web",
                    "iat": now,
                    "exp": now + lifetime,
                    "nonce": auth["nonce"][0],
                    "name": "Local fixture reviewer",
                }
                access = {
                    "iss": fixture.issuer,
                    "sub": "fixture-reviewer",
                    "aud": "fixture-api",
                    "iat": now,
                    "exp": now + lifetime,
                    "azp": "fixture-web",
                }
                if attack == "nonce":
                    identity["nonce"] = "wrong-nonce"
                if attack == "id-audience":
                    identity["aud"] = "other-client"
                if attack == "api-audience":
                    access["aud"] = "other-api"
                if attack == "expired":
                    identity["exp"] = access["exp"] = now - 120
                if attack == "access-subject":
                    access["sub"] = "other-reviewer"
                if attack == "future":
                    identity["iat"] = now + 600
                signing = fixture.rogue if attack == "signature" else fixture.key
                with fixture.lock:
                    fixture.exchanges += 1
                self.reply(
                    200,
                    {
                        "token_type": "Bearer",
                        "expires_in": lifetime,
                        "access_token": jwt.encode(
                            access,
                            fixture.key,
                            algorithm="RS256",
                            headers={"kid": "local-fixture-key"},
                        ),
                        "id_token": jwt.encode(
                            identity,
                            signing,
                            algorithm="RS256",
                            headers={"kid": "local-fixture-key"},
                        ),
                        "refresh_token": "fixture-refresh-token-must-never-leave-server",
                    },
                )

            def api(self):
                raw = self.body() if self.command == "POST" else b""
                bearer = self.headers.get("Authorization", "")
                try:
                    payload = jwt.decode(
                        bearer.removeprefix("Bearer "),
                        fixture.key.public_key(),
                        algorithms=["RS256"],
                        issuer=fixture.issuer,
                        audience="fixture-api",
                    )
                    assert payload["sub"] == "fixture-reviewer"
                except (jwt.PyJWTError, AssertionError):
                    return self.reply(401, {"code": "unauthorized"})
                with fixture.lock:
                    fixture.api_calls += 1
                    mode = fixture.api_mode
                if mode != "ok":
                    return self.reply(int(mode), {"code": "fixture_denied"})
                if urlsplit(self.path).path == "/api/v1/fixture-binary":
                    data = bytes(range(256)) * 512
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header(
                        "Set-Cookie", "upstream-token=must-be-removed; Secure; HttpOnly"
                    )
                    self.end_headers()
                    for start in range(0, len(data), 4096):
                        self.wfile.write(data[start : start + 4096])
                    return
                self.reply(
                    200,
                    {
                        "authenticated": True,
                        "bytes": len(raw),
                        "sha256": hashlib.sha256(raw).hexdigest(),
                        "test_identity_header": self.headers.get("x-test-subject") is not None,
                    },
                    {"Set-Cookie": "upstream-token=must-be-removed; Secure; HttpOnly"},
                )

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.issuer = "https://127.0.0.1:" + str(self.server.server_port)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(root / "server.pem", root / "server-key.pem")
        self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


class Harness:
    def __init__(self, statepath):
        self.statepath, self.state = statepath, load(statepath)
        self.root = Path(self.state["root"])
        self.node = shutil.which("node")
        self.ports = [available_port(), available_port()]
        assert self.ports[0] != self.ports[1]
        self.origin = "https://127.0.0.1:" + str(self.ports[0])
        self.context = ssl.create_default_context(cafile=str(self.root / "ca.pem"))
        self.provider = ProtocolFixture(self.root, self.origin, self.state["client_secret"])
        self.environment = {
            "PATH": os.environ["PATH"],
            "HOME": os.environ["HOME"],
            "LANG": "C.UTF-8",
            "NODE_ENV": "production",
            "NODE_EXTRA_CA_CERTS": str(self.root / "ca.pem"),
        }
        self.configs, self.workers, self.logs = [], [], []
        try:
            for i, port in enumerate(self.ports):
                config = {
                    "port": port,
                    "cert": str(self.root / "server.pem"),
                    "key": str(self.root / "server-key.pem"),
                    "env": {
                        "CIVICTRACE_BROWSER_AUTH": "oidc",
                        "CIVICTRACE_APP_ORIGIN": self.origin,
                        "CIVICTRACE_OIDC_ISSUER": self.provider.issuer,
                        "CIVICTRACE_OIDC_CLIENT_ID": "fixture-web",
                        "CIVICTRACE_OIDC_CLIENT_SECRET": self.state["client_secret"],
                        "CIVICTRACE_OIDC_API_AUDIENCE": "fixture-api",
                        "CIVICTRACE_SESSION_REDIS_URL": self.state["redis_url"],
                        "CIVICTRACE_SESSION_ENCRYPTION_KEY": self.state["encryption_key"],
                        "CIVICTRACE_API_BASE_URL": self.provider.issuer + "/api/v1",
                    },
                }
                path = self.root / f"replica-{i}.json"
                private_json(path, config)
                self.configs.append(path)
                self.logs.append((self.root / f"replica-{i}.log").open("w"))
                self.workers.append(self.spawn(i))
            for i in range(2):
                self.wait_ready(i)
        except BaseException:
            self.stop()
            raise

    def spawn(self, i):
        return subprocess.Popen(  # noqa:S603 -- fixed compiled adapter and guarded config
            [self.node, str(self.root / "worker/worker.mjs"), str(self.configs[i])],
            env=self.environment,
            stdin=subprocess.DEVNULL,
            stdout=self.logs[i],
            stderr=self.logs[i],
        )  # noqa:S603 -- fixed compiled adapter, guarded fixture config

    def wait_ready(self, i):
        deadline = time.monotonic() + 15
        while True:
            assert self.workers[i].poll() is None, "Local fixture replica exited before readiness"
            try:
                if self.request(i, "/__fixture/ready").status == 200:
                    return
            except OSError:
                pass
            assert time.monotonic() < deadline, "Local fixture replica readiness timeout"
            time.sleep(0.05)

    def stop(self):
        for child in self.workers:
            child.terminate()
        for child in self.workers:
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=5)
        for log in self.logs:
            log.close()
        self.provider.stop()

    def request_url(self, url, method="GET", body=None, headers=None):
        parts = urlsplit(url)
        assert parts.hostname in {"127.0.0.1", "localhost"}
        connection = http.client.HTTPSConnection(
            parts.hostname, parts.port, context=self.context, timeout=8
        )
        try:
            connection.request(
                method, urlunsplit(("", "", parts.path, parts.query, "")), body, headers or {}
            )
            response = connection.getresponse()
            return Reply(response.status, response.getheaders(), response.read())
        finally:
            connection.close()

    def request(self, i, path, method="GET", jar="", headers=None, body=None):
        values = {"cookie": jar, **(headers or {})}
        return self.request_url(f"https://127.0.0.1:{self.ports[i]}" + path, method, body, values)

    def begin(self, attack=""):
        response = self.request(
            0,
            "/auth/login",
            "POST",
            headers={"origin": self.origin, "content-type": "application/x-www-form-urlencoded"},
            body="returnTo=%2Fcases",
        )
        assert response.status == 303, "Login initiation refused"
        target = response.header("location")
        if attack:
            target += "&fixture_attack=" + attack
        authorization = self.request_url(target)
        assert authorization.status == 302, "Fixture issuer refused authorization contract"
        callback = urlsplit(authorization.header("location"))
        return response.cookies(), callback.path + "?" + callback.query

    def signed_in(self, attack=""):
        jar, callback = self.begin(attack)
        response = self.request(1, callback, jar=jar)
        assert response.header("location") == self.origin + "/cases", (
            "Callback did not establish session"
        )
        return response.cookies(), response

    def session_key(self, jar):
        identity = dict(part.split("=", 1) for part in jar.split("; "))["__Host-ct_session"]
        prefix = hashlib.sha256(
            json.dumps(
                [self.origin, self.provider.issuer, "fixture-web", "fixture-api"],
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        return "ct:bff:" + prefix + ":session:" + hashlib.sha256(identity.encode()).hexdigest()

    def csrf(self, jar):
        return dict(part.split("=", 1) for part in jar.split("; "))["__Host-ct_csrf"]


@pytest.fixture(scope="module")
def live():
    path = os.environ.get("CIVICTRACE_BROWSER_FIXTURE_STATE")
    assert path, "Run scripts/verify_browser_identity.py with owned TLS fixture state"
    action(Path(path), "resume")
    harness = Harness(Path(path))
    try:
        yield harness
    finally:
        harness.stop()


def test_real_https_login_shared_encrypted_session(live):
    jar, response = live.signed_in()
    assert live.workers[0].pid != live.workers[1].pid
    assert all(live.request(i, "/auth/session", jar=jar).status == 200 for i in range(2))
    assert b"accessToken" not in live.request(0, "/auth/session", jar=jar).body
    assert b"fixture-refresh-token" not in response.body
    for key, value in response.headers:
        if key.lower() == "set-cookie":
            assert "Secure" in value and "Path=/" in value and "Domain=" not in value
            if not value.startswith("__Host-ct_csrf"):
                assert "HttpOnly" in value
    with admin(load(live.statepath)) as client:
        record = client.get(live.session_key(jar))
        assert record and b"fixture-reviewer" not in record and b"accessToken" not in record
        assert 1 <= client.ttl(live.session_key(jar)) <= 120


def test_actual_cross_process_callback_race(live):
    jar, callback = live.begin()
    before = live.provider.exchanges
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda i: live.request(i, callback, jar=jar), range(2)))
    assert sum(r.header("location") == live.origin + "/cases" for r in replies) == 1
    assert live.provider.exchanges == before + 1


def test_wrong_state_consumes_attempt_before_real_exchange(live):
    jar, callback = live.begin()
    before = live.provider.exchanges
    bad = callback.replace("state=", "state=wrong")
    assert "sign_in_failed" in live.request(1, bad, jar=jar).header("location")
    assert "sign_in_failed" in live.request(0, callback, jar=jar).header("location")
    assert live.provider.exchanges == before


def test_callback_replay_is_denied_across_processes(live):
    jar, callback = live.begin()
    assert live.request(1, callback, jar=jar).header("location") == live.origin + "/cases"
    before = live.provider.exchanges
    assert "sign_in_failed" in live.request(0, callback, jar=jar).header("location")
    assert live.provider.exchanges == before


@pytest.mark.parametrize(
    "attack",
    ["nonce", "id-audience", "api-audience", "signature", "expired", "access-subject", "future"],
)
def test_real_signed_token_attacks_fail_closed(live, attack):
    jar, callback = live.begin(attack)
    before = live.provider.exchanges
    response = live.request(1, callback, jar=jar)
    assert live.provider.exchanges == before + 1
    assert "sign_in_failed" in response.header("location")
    assert "__Host-ct_session=" not in response.cookies()


def test_real_proxy_csrf_and_identity_override(live):
    jar, _ = live.signed_in()
    before = live.provider.api_calls
    assert live.request(1, "/api/v1/probe", "POST", jar=jar, body=b"blocked").status == 403
    assert (
        live.request(
            0,
            "/api/v1/probe",
            "POST",
            jar=jar,
            headers={"origin": "https://foreign.test", "x-civictrace-csrf": live.csrf(jar)},
            body=b"blocked",
        ).status
        == 403
    )
    assert live.provider.api_calls == before
    body = b"local-fixture-upload\x00" * 8192
    response = live.request(
        1,
        "/api/v1/probe",
        "POST",
        jar=jar,
        headers={
            "origin": live.origin,
            "x-civictrace-csrf": live.csrf(jar),
            "authorization": "Bearer forged-client-token",
            "x-test-subject": "other-user",
        },
        body=body,
    )
    assert response.status == 200
    result = json.loads(response.body)
    assert result["bytes"] == len(body) and result["sha256"] == hashlib.sha256(body).hexdigest()
    assert result["test_identity_header"] is False
    assert not response.header("set-cookie")


def test_upstream_403_preserves_and_401_revokes_shared_session(live):
    jar, _ = live.signed_in()
    try:
        live.provider.api_mode = "403"
        assert live.request(0, "/api/v1/probe", jar=jar).status == 403
        assert live.request(1, "/auth/session", jar=jar).status == 200
        live.provider.api_mode = "401"
        assert live.request(1, "/api/v1/probe", jar=jar).status == 401
        assert live.request(0, "/auth/session", jar=jar).status == 401
    finally:
        live.provider.api_mode = "ok"


def test_logout_invalidates_other_process_and_replay(live):
    jar, _ = live.signed_in()
    response = live.request(
        0,
        "/auth/logout",
        "POST",
        jar=jar,
        headers={"origin": live.origin, "x-civictrace-csrf": live.csrf(jar)},
    )
    assert response.status == 303
    assert live.request(1, "/auth/session", jar=jar).status == 401
    assert (
        live.request(
            0, "/api/v1/probe", jar=jar, headers={"authorization": "Bearer fake:fallback"}
        ).status
        == 401
    )


def test_actual_short_token_and_redis_ttl_expire(live):
    jar, _ = live.signed_in("short")
    time.sleep(2.1)
    with admin(load(live.statepath)) as client:
        assert client.get(live.session_key(jar)) is None
    assert live.request(0, "/auth/session", jar=jar).status == 401


def test_actual_tls_hostname_plaintext_and_acl_enforcement(live):
    state = load(live.statepath)
    port = state["redis"]["port"]
    with socket.create_connection(("127.0.0.1", port), timeout=3) as raw:
        with pytest.raises(ssl.SSLCertVerificationError):
            live.context.wrap_socket(raw, server_hostname="foreign.test")
    with socket.create_connection(("127.0.0.1", port), timeout=3) as raw:
        raw.sendall(b"*1\r\n$4\r\nPING\r\n")
        with suppress(ConnectionResetError, TimeoutError):
            assert b"PONG" not in raw.recv(128)
    with Redis.from_url(
        state["redis_url"], ssl_ca_certs=str(live.root / "ca.pem"), ssl_check_hostname=True
    ) as client:
        assert client.ping()
        with pytest.raises(NoPermissionError):
            client.get("foreign:credential")
        with pytest.raises(NoPermissionError):
            client.flushdb()
    with Redis(
        host="127.0.0.1", port=port, ssl=True, ssl_ca_certs=str(live.root / "ca.pem")
    ) as anonymous:
        with pytest.raises(AuthenticationError):
            anonymous.ping()


@pytest.mark.parametrize("fault", ["untrusted-ca", "wrong-password"])
def test_actual_node_store_refuses_tls_or_auth_failure(live, fault):
    environment = dict(live.environment)
    config = json.loads(live.configs[0].read_text())
    if fault == "untrusted-ca":
        environment.pop("NODE_EXTRA_CA_CERTS")
    else:
        parsed = urlsplit(config["env"]["CIVICTRACE_SESSION_REDIS_URL"])
        config["env"]["CIVICTRACE_SESSION_REDIS_URL"] = (
            f"rediss://ct_session:wrong@127.0.0.1:{parsed.port}/0"
        )
    path = live.root / (fault + ".json")
    private_json(path, config)
    result = subprocess.run(  # noqa:S603 -- fixed local fixture executable and guarded paths
        [live.node, str(live.root / "worker/worker.mjs"), str(path), "--redis-probe"],
        env=environment,
        capture_output=True,
        timeout=10,
        text=True,
        check=False,
    )  # noqa:S603
    assert result.returncode == 1 and '"connected":false' in result.stdout


def test_actual_redis_outage_restart_without_process_fallback(live):
    jar, _ = live.signed_in()
    action(live.statepath, "stop")
    try:
        for i in range(2):
            response = live.request(i, "/auth/session", jar=jar)
            assert response.status == 503
            assert b"rediss:" not in response.body and b"fixture-reviewer" not in response.body
            assert (
                live.request(
                    i, "/api/v1/probe", jar=jar, headers={"authorization": "Bearer fake:fallback"}
                ).status
                == 503
            )
    finally:
        action(live.statepath, "resume")
    deadline = time.monotonic() + 12
    while not all(live.request(i, "/auth/session", jar=jar).status == 200 for i in range(2)):
        assert time.monotonic() < deadline, (
            "Same auth processes did not recover TLS Redis connections"
        )
        time.sleep(0.1)


def test_owned_redis_record_loss_signs_out_both_processes(live):
    jar, _ = live.signed_in()
    with admin(load(live.statepath)) as client:
        client.flushdb()  # Only this verified private browser fixture; never a shared broker/store.
    assert all(live.request(i, "/auth/session", jar=jar).status == 401 for i in range(2))


def test_actual_ciphertext_is_bound_to_session_key(live):
    jar1, _ = live.signed_in()
    jar2, _ = live.signed_in()
    with admin(load(live.statepath)) as client:
        client.set(live.session_key(jar2), client.get(live.session_key(jar1)), ex=30)
    assert live.request(1, "/auth/session", jar=jar2).status == 401
    assert live.request(0, "/auth/session", jar=jar1).status == 200


def test_key_rotation_rejects_old_records(live):
    jar, _ = live.signed_in()
    original = json.loads(live.configs[1].read_text())
    rotated = copy.deepcopy(original)
    rotated["env"]["CIVICTRACE_SESSION_ENCRYPTION_KEY"] = secrets.token_urlsafe(32)
    live.workers[1].terminate()
    live.workers[1].wait(timeout=5)
    try:
        private_json(live.configs[1], rotated)
        live.workers[1] = live.spawn(1)
        live.wait_ready(1)
        assert live.request(1, "/auth/session", jar=jar).status == 401
        assert live.request(0, "/auth/session", jar=jar).status == 401
    finally:
        live.workers[1].terminate()
        live.workers[1].wait(timeout=5)
        private_json(live.configs[1], original)
        live.workers[1] = live.spawn(1)
        live.wait_ready(1)


def test_forged_fixture_state_cannot_stop_service(live):
    forged = copy.deepcopy(live.state)
    forged["redis"]["image"] = "sha256:" + "0" * 64
    path = live.root / "forged-state.json"
    private_json(path, forged)
    with pytest.raises(ValueError):
        action(path, "stop")
    with admin(load(live.statepath)) as client:
        assert client.ping()
