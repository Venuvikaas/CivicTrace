"""Real local discovery/JWKS HTTP and ephemeral JWTs; no external IdP or user data."""

from __future__ import annotations

import base64
import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi.testclient import TestClient

from apps.api.main import app
from civictrace.infrastructure.auth_config import AuthConfigurationError, auth_settings
from civictrace.infrastructure.oidc_real import issuer_verifier


@pytest.fixture
def issuer(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private.public_key()))
    public.update(kid="one", alg="RS256", use="sig")
    state: dict[str, Any] = {"keys": [public], "calls": [], "status": 200}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            pass

        def do_GET(self) -> None:
            state["calls"].append(self.path)
            if state.get("delay"):
                time.sleep(3)
            body = (
                {
                    "issuer": state.get("metadata_issuer", state["issuer"]),
                    "jwks_uri": state.get("jwks_uri", state["issuer"] + "/keys"),
                }
                if self.path.endswith("openid-configuration")
                else {"keys": state["keys"]}
            )
            encoded = state.get("body", json.dumps(body).encode())
            self.send_response(state["status"])
            self.send_header("Content-Length", str(len(encoded)))
            if state["status"] == 302:
                self.send_header("Location", "http://example.invalid/never-follow")
            self.end_headers()
            try:
                self.wfile.write(encoded)
            except BrokenPipeError:
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state.update(issuer=f"http://127.0.0.1:{server.server_port}", private=private)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("CIVICTRACE_ENV", "test")
    monkeypatch.setenv("AUTH_MODE", "oidc")
    monkeypatch.setenv("OIDC_ISSUER", state["issuer"])
    monkeypatch.setenv("OIDC_CLIENT_ID", "local-api")
    issuer_verifier.cache_clear()
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        issuer_verifier.cache_clear()


def token(issuer: dict[str, Any], **changes: Any) -> str:
    claims = {
        "iss": issuer["issuer"],
        "aud": "local-api",
        "sub": "verified-human",
        "iat": int(time.time()) - 1,
        "exp": int(time.time()) + 120,
        "nbf": int(time.time()) - 1,
    }
    claims.update(changes)
    return jwt.encode(claims, issuer["private"], algorithm="RS256", headers={"kid": "one"})


@pytest.mark.parametrize("mode", ["fake", "oidc", "", "invalid"])
def test_production_configuration_fails_closed(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    monkeypatch.delenv("CIVICTRACE_ENV", raising=False)
    monkeypatch.setenv("AUTH_MODE", mode)
    monkeypatch.delenv("OIDC_ISSUER", raising=False)
    monkeypatch.delenv("OIDC_CLIENT_ID", raising=False)
    with pytest.raises(AuthConfigurationError), TestClient(app):
        pass


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/realm",
        "https://user:secret@idp.invalid",
        "http://localhost.evil/realm",
        "https://idp.invalid?q=secret",
    ],
)
def test_production_refuses_insecure_endpoints(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    monkeypatch.setenv("CIVICTRACE_ENV", "production")
    monkeypatch.setenv("AUTH_MODE", "oidc")
    monkeypatch.setenv("OIDC_ISSUER", url)
    monkeypatch.setenv("OIDC_CLIENT_ID", "client")
    with pytest.raises(AuthConfigurationError) as error:
        auth_settings()
    assert "secret" not in str(error.value)


def test_production_headers_and_fake_tokens_never_provision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CIVICTRACE_ENV", "production")
    monkeypatch.setenv("AUTH_MODE", "oidc")
    monkeypatch.setenv("OIDC_ISSUER", "https://idp.invalid/realm")
    monkeypatch.setenv("OIDC_CLIENT_ID", "client")
    with TestClient(app) as client:
        for headers in (
            {},
            {"x-test-subject": "admin"},
            {"authorization": "Bearer fake:test:admin"},
        ):
            response = client.post(
                "/api/v1/workspaces", json={"name": "forbidden"}, headers=headers
            )
            assert response.status_code == 401
            assert "internal_error" not in response.text


def test_explicit_development_and_no_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CIVICTRACE_ENV", "development")
    monkeypatch.setenv("AUTH_MODE", "fake")
    with TestClient(app) as client:
        assert app.state.auth_profile == "development"
        assert (
            client.post(
                "/api/v1/workspaces",
                json={"name": "local"},
                headers={"x-test-subject": "auth-boundary-dev"},
            ).status_code
            == 201
        )
    monkeypatch.setenv("AUTH_MODE", "oidc")
    monkeypatch.delenv("OIDC_ISSUER", raising=False)
    with pytest.raises(AuthConfigurationError), TestClient(app):
        pass


@pytest.mark.parametrize(
    "change",
    [
        {"exp": 1},
        {"aud": "other"},
        {"iss": "https://other.invalid"},
        {"nbf": 4102444800},
        {"iat": 4102444800},
        {"sub": ""},
    ],
)
def test_invalid_claims_return_controlled_401(
    issuer: dict[str, Any], change: dict[str, Any]
) -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/workspaces",
            json={"name": "reject"},
            headers={"authorization": "Bearer " + token(issuer, **change)},
        )
        assert response.status_code == 401, response.text
        assert "verified-human" not in response.text


def test_real_signature_valid_token_and_rotation(issuer: dict[str, Any]) -> None:
    verifier = issuer_verifier(auth_settings())
    assert verifier.validate(token(issuer))["sub"] == "verified-human"
    assert issuer["calls"] == ["/.well-known/openid-configuration", "/keys"]
    second = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(second.public_key()))
    jwk.update(kid="two", alg="RS256")
    issuer["keys"].append(jwk)
    claims = jwt.decode(token(issuer), options={"verify_signature": False})
    rotated = jwt.encode(claims, second, algorithm="RS256", headers={"kid": "two"})
    verifier.refreshed -= 6  # Advance cache eligibility, never verification or signature results.
    assert verifier.validate(rotated)["iss"] == issuer["issuer"]
    with TestClient(app) as client:
        result = client.post(
            "/api/v1/workspaces",
            json={"name": "validated-local-issuer"},
            headers={"authorization": "Bearer " + token(issuer)},
        )
        assert result.status_code == 201, result.text


@pytest.mark.parametrize(
    "attack", ["forged", "unknown-kid", "hs256", "malformed", "token-url", "missing-exp"]
)
def test_hostile_tokens_rejected(issuer: dict[str, Any], attack: str) -> None:
    value = token(issuer)
    claims = jwt.decode(value, options={"verify_signature": False})
    if attack == "forged":
        value = jwt.encode(
            claims,
            rsa.generate_private_key(public_exponent=65537, key_size=2048),
            algorithm="RS256",
            headers={"kid": "one"},
        )
    elif attack == "unknown-kid":
        value = jwt.encode(claims, issuer["private"], algorithm="RS256", headers={"kid": "unknown"})
    elif attack == "hs256":
        value = jwt.encode(claims, "synthetic-test-only-key-material-32-bytes", algorithm="HS256")
    elif attack == "malformed":
        value = "not-a-token-secret"
    elif attack == "token-url":
        value = jwt.encode(
            claims,
            issuer["private"],
            algorithm="RS256",
            headers={"kid": "one", "jku": "https://example.invalid/never"},
        )
    else:
        claims.pop("exp")
        value = jwt.encode(claims, issuer["private"], algorithm="RS256", headers={"kid": "one"})
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/workspaces",
            json={"name": "rejected"},
            headers={"authorization": "Bearer " + value},
        )
        assert response.status_code == 401, response.text
        assert value not in response.text
    if attack in {"hs256", "malformed", "token-url"}:
        assert issuer["calls"] == []


@pytest.mark.parametrize(
    "failure",
    ["unavailable", "malformed", "issuer", "foreign-jwks", "oversize", "redirect", "bad-key"],
)
def test_provider_failure_is_safe_503(issuer: dict[str, Any], failure: str) -> None:
    if failure == "unavailable":
        issuer["status"] = 503
    elif failure == "malformed":
        issuer["body"] = b"{not-json-private-content"
    elif failure == "issuer":
        issuer["metadata_issuer"] = "https://other.invalid"
    elif failure == "foreign-jwks":
        issuer["jwks_uri"] = "http://example.invalid/never"
    elif failure == "oversize":
        issuer["body"] = b"x" * 65_537
    elif failure == "redirect":
        issuer["status"] = 302
    else:
        issuer["keys"] = [{"kid": "one", "alg": "RS256", "kty": "RSA", "n": "bad"}]
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/workspaces",
            json={"name": "unavailable"},
            headers={"authorization": "Bearer " + token(issuer)},
        )
        assert response.status_code == 503, response.text
        assert "private-content" not in response.text and "invalid/never" not in response.text
    assert set(issuer["calls"]) <= {"/.well-known/openid-configuration", "/keys"}


def test_es256_supported(issuer: dict[str, Any]) -> None:
    private = ec.generate_private_key(ec.SECP256R1())
    key = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(private.public_key()))
    key.update(kid="ec", alg="ES256")
    issuer["keys"] = [key]
    claims = jwt.decode(token(issuer), options={"verify_signature": False})
    value = jwt.encode(claims, private, algorithm="ES256", headers={"kid": "ec"})
    assert issuer_verifier(auth_settings()).validate(value)["sub"] == "verified-human"


@pytest.mark.parametrize("claim", ["exp", "iat", "nbf"])
def test_nonfinite_dates_are_controlled_authentication_errors(
    issuer: dict[str, Any], claim: str
) -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/workspaces",
            json={"name": "rejected-nonfinite"},
            headers={"authorization": "Bearer " + token(issuer, **{claim: float("inf")})},
        )
        assert response.status_code == 401, response.text


def test_http_timeout_is_bounded_and_unavailable(issuer: dict[str, Any]) -> None:
    issuer["delay"] = True
    start = time.monotonic()
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/workspaces",
            json={"name": "timeout"},
            headers={"authorization": "Bearer " + token(issuer)},
        )
        assert response.status_code == 503
    assert time.monotonic() - start < 10


def test_expired_cache_is_not_used_during_outage(issuer: dict[str, Any]) -> None:
    from civictrace.infrastructure.oidc_real import IdentityProviderUnavailable

    verifier = issuer_verifier(auth_settings())
    assert verifier.validate(token(issuer))["sub"] == "verified-human"
    issuer["status"] = 503
    verifier.expires = 0
    verifier.refreshed -= 6
    with pytest.raises(IdentityProviderUnavailable):
        verifier.validate(token(issuer))
    calls = len(issuer["calls"])
    with pytest.raises(IdentityProviderUnavailable):
        verifier.validate(token(issuer))
    assert len(issuer["calls"]) == calls


def test_deep_unverified_header_is_rejected_before_discovery(issuer: dict[str, Any]) -> None:
    header = b'{"alg":"RS256","kid":"one","extra":' + b"[" * 1100 + b"0" + b"]" * 1100 + b"}"
    value = base64.urlsafe_b64encode(header).decode().rstrip("=") + ".e30.signature"
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/workspaces",
            json={"name": "deep-header"},
            headers={"authorization": "Bearer " + value},
        )
        assert response.status_code == 401, response.text
    assert issuer["calls"] == []


@pytest.mark.parametrize("authorization", ["Bearer", "Bearer ", "Bearer not-a-jwt", "Basic secret"])
def test_malformed_authorization_headers_are_not_server_errors(
    issuer: dict[str, Any], authorization: str
) -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/workspaces",
            json={"name": "malformed"},
            headers={"authorization": authorization},
        )
        assert response.status_code == 401, response.text
        assert "secret" not in response.text
