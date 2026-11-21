"""The unchanged live identity matrix, now through packaged Next.js and HTTPS ingress."""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from scripts.disposable_browser_identity import action
from tests.packaged_identity_fixture import PackagedHarness
from tests.test_browser_identity_linux import (  # noqa:F401 -- reuse actual assertions, not a stub
    test_actual_ciphertext_is_bound_to_session_key,
    test_actual_cross_process_callback_race,
    test_actual_node_store_refuses_tls_or_auth_failure,
    test_actual_redis_outage_restart_without_process_fallback,
    test_actual_short_token_and_redis_ttl_expire,
    test_actual_tls_hostname_plaintext_and_acl_enforcement,
    test_callback_replay_is_denied_across_processes,
    test_forged_fixture_state_cannot_stop_service,
    test_key_rotation_rejects_old_records,
    test_logout_invalidates_other_process_and_replay,
    test_owned_redis_record_loss_signs_out_both_processes,
    test_real_https_login_shared_encrypted_session,
    test_real_proxy_csrf_and_identity_override,
    test_real_signed_token_attacks_fail_closed,
    test_upstream_403_preserves_and_401_revokes_shared_session,
    test_wrong_state_consumes_attempt_before_real_exchange,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not os.environ.get("CIVICTRACE_PACKAGED_WEB_TEST_STATE"),
        reason="Use verify_packaged_identity.py with an owned Linux TLS fixture",
    ),
]


@pytest.fixture(scope="module")
def live():
    supplied = os.environ.get("CIVICTRACE_PACKAGED_WEB_TEST_STATE")
    assert supplied
    path = Path(supplied)
    action(path, "resume")
    harness = PackagedHarness(path)
    try:
        yield harness
    finally:
        harness.stop()


def test_packaged_account_page_and_real_static_assets(live):
    reply = live.request(0, "/login")
    assert reply.status == 200 and b"Sign in" in reply.body
    scripts = re.findall(rb'<script[^>]+src="([^"]+)"', reply.body)
    assert scripts
    for src in scripts:
        assert src.startswith(b"/_next/")
        asset = live.request(1, src.decode())
        assert asset.status == 200
        assert "javascript" in asset.header("content-type")


def test_packaged_login_preserves_origin_csrf_denial(live):
    before = live.provider.exchanges
    reply = live.request(
        0,
        "/auth/login",
        "POST",
        headers={
            "origin": "https://foreign.test",
            "content-type": "application/x-www-form-urlencoded",
        },
        body="returnTo=%2Fcases",
    )
    assert reply.status == 403
    assert live.provider.exchanges == before


@pytest.mark.parametrize(
    "overrides",
    [
        {"Host": "foreign.test"},
        {"X-Forwarded-Host": "foreign.test"},
        {"X-Forwarded-Proto": "http"},
        {"X-Forwarded-Proto": "https,http"},
    ],
)
def test_packaged_backend_refuses_inconsistent_ingress_metadata(live, overrides):
    canonical = urlsplit(live.origin).netloc
    headers = {
        "Host": canonical,
        "X-Forwarded-Host": canonical,
        "X-Forwarded-Proto": "https",
        **overrides,
    }
    connection = http.client.HTTPConnection("127.0.0.1", live.backends[0], timeout=5)
    try:
        connection.request("GET", "/auth/session", headers=headers)
        reply = connection.getresponse()
        assert reply.status == 403
        assert json.loads(reply.read())["code"] == "request_origin_rejected"
    finally:
        connection.close()


def test_packaged_proxy_preserves_binary_download(live):
    jar, _ = live.signed_in()
    reply = live.request(0, "/api/v1/fixture-binary", jar=jar)
    assert reply.status == 200
    expected = bytes(range(256)) * 512
    assert hashlib.sha256(reply.body).digest() == hashlib.sha256(expected).digest()
    assert reply.header("content-type") == "application/octet-stream"
    assert not reply.header("set-cookie")


def test_ingress_overwrites_client_supplied_forwarding_authority(live):
    reply = live.request(
        1,
        "/auth/login",
        "POST",
        headers={
            "origin": live.origin,
            "content-type": "application/x-www-form-urlencoded",
            "Host": "foreign.test",
            "X-Forwarded-Host": "foreign.test",
            "X-Forwarded-Proto": "http",
            "Forwarded": "host=foreign.test;proto=http",
        },
        body="returnTo=%2Fcases",
    )
    assert reply.status == 303
    assert reply.header("location").startswith(live.provider.issuer + "/authorize?")
