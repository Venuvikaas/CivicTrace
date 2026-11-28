"""Actual production Dockerfile image, two rootless app containers and real Chromium."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from scripts.disposable_browser_identity import action
from scripts.disposable_services import control
from tests.container_identity_fixture import ImageHarness
from tests.test_packaged_browser_identity_linux import (  # noqa:F401 -- unchanged shared matrix
    test_actual_ciphertext_is_bound_to_session_key,
    test_actual_cross_process_callback_race,
    test_actual_node_store_refuses_tls_or_auth_failure,
    test_actual_redis_outage_restart_without_process_fallback,
    test_actual_short_token_and_redis_ttl_expire,
    test_actual_tls_hostname_plaintext_and_acl_enforcement,
    test_callback_replay_is_denied_across_processes,
    test_forged_fixture_state_cannot_stop_service,
    test_ingress_overwrites_client_supplied_forwarding_authority,
    test_key_rotation_rejects_old_records,
    test_logout_invalidates_other_process_and_replay,
    test_owned_redis_record_loss_signs_out_both_processes,
    test_packaged_account_page_and_real_static_assets,
    test_packaged_backend_refuses_inconsistent_ingress_metadata,
    test_packaged_login_preserves_origin_csrf_denial,
    test_packaged_proxy_preserves_binary_download,
    test_real_https_login_shared_encrypted_session,
    test_real_proxy_csrf_and_identity_override,
    test_real_signed_token_attacks_fail_closed,
    test_upstream_403_preserves_and_401_revokes_shared_session,
    test_wrong_state_consumes_attempt_before_real_exchange,
)
from tests.test_packaged_browser_journey_linux import (  # noqa:F401 -- actual sandboxed browser
    test_real_chromium_login_csrf_upload_logout_and_certificate_validation,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not os.environ.get("CIVICTRACE_WEB_IMAGE_TEST_STATE"),
        reason="Explicit owned fixture and immutable image required; use the strict entry point",
    ),
]


@pytest.fixture(scope="module")
def live():
    path = Path(os.environ["CIVICTRACE_WEB_IMAGE_TEST_STATE"])
    action(path, "resume")
    harness = ImageHarness(path)
    try:
        yield harness
    finally:
        harness.stop()


def test_web_image_ownership_guard_cannot_stop_foreign_identity(live):
    process = live.workers[0]
    expected = process.expected_image
    process.expected_image = "sha256:" + "0" * 64
    try:
        with pytest.raises(ValueError):
            process.terminate()
    finally:
        process.expected_image = expected
    assert process.poll() is None


def test_web_image_actual_nonroot_readonly_and_resource_controls(live):
    code = """const fs=require("node:fs"); const status=fs.readFileSync("/proc/self/status","utf8");
const field=name=>status.split(String.fromCharCode(10))
.find(line=>line.startsWith(name+":"))?.split(":")[1].trim();
let rootWrite=false;try{fs.writeFileSync("/app/fixture-denied","x");rootWrite=true;}catch{}
fs.writeFileSync("/tmp/ct-web-scratch","fixture");
fs.writeFileSync("/app/.next/cache/ct-web-cache","fixture");
const cg=name=>fs.readFileSync("/sys/fs/cgroup/"+name,"utf8").trim();
console.log(JSON.stringify({uid:process.getuid(),gid:process.getgid(),rootWrite,
noNewPrivs:field("NoNewPrivs"),seccomp:field("Seccomp"),caps:field("CapEff"),
memory:cg("memory.max"),swap:cg("memory.swap.max"),pids:cg("pids.max"),cpu:cg("cpu.max"),
environmentKeys:Object.keys(process.env).sort()}));"""
    observed = []
    for process in live.workers:
        process.validate()
        result = json.loads(control(["exec", process.identity, "node", "-e", code]))
        assert result["uid"] == result["gid"] == 1000
        assert not result["rootWrite"]
        assert result["noNewPrivs"] == "1" and result["seccomp"] == "2"
        assert int(result["caps"], 16) == 0
        assert result["memory"] == "536870912" and result["swap"] == "0"
        assert result["pids"] == "128" and result["cpu"] == "100000 100000"
        assert not any("DATABASE" in key or "SIGNING" in key for key in result["environmentKeys"])
        observed.append(result)
    (live.root / "web-runtime-controls.json").write_text(json.dumps(observed, indent=2) + "\n")
