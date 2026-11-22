"""Deploy validation probe (Phase-12 task T5 hardening).

Proves the composed stack is actually usable, not merely booted:

1. readiness: poll {api_base}/openapi.json until it answers (correct
   contract path; the app serves OpenAPI at /api/v1/openapi.json);
2. liveness: GET {api_base}/health/live (dependency-free by design);
3. DB write: POST {api_base}/workspaces (inserts a row);
4. DB write through RLS: POST {api_base}/workspaces/{id}/cases;
5. DB read through RLS: GET {api_base}/cases/{id}.

Steps 3-5 use AUTH_MODE=fake test headers (the compose default), so any
missing schema or unreachable database surfaces as a non-2xx and fails
the probe. The probe rows live in the ephemeral CI volumes, which the
deploy job destroys with `docker compose down -v`.

The positive probe requires real ordered migrations and separated runtime/control
roles. CI creates an owned cluster for that path. The legacy privileged Compose
profile is tested with --expect-control-role-refusal; its refusal is not a
deployment-readiness pass.

Stdlib only. Exits 0 only when every step passes; prints a JSON summary.
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request


def _request(
    method: str,
    url: str,
    body: dict[str, object] | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, str]:
    # Scheme allowlist: the probe target is operator-supplied (--api-base),
    # so refuse file:/custom schemes instead of auditing each call site.
    if not url.startswith(("http://", "https://")):
        return -1, f"refused non-http(s) URL: {url[:80]}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, method=method)  # noqa: S310
    request.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    try:
        # Scheme allowlisted at function top (http/https only); the audit
        # rule cannot see that control, hence the scoped suppression below.
        # nosemgrep: dynamic-urllib-use-detected
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")
    except OSError as e:
        return -1, str(e)


def main() -> int:
    ap = argparse.ArgumentParser(prog="civictrace deploy-probe")
    ap.add_argument("--api-base", default="http://localhost:8000/api/v1")
    ap.add_argument("--timeout", type=float, default=300.0)
    ap.add_argument("--issuer", default="deploy-probe")
    ap.add_argument("--subject", default="probe")
    ap.add_argument("--expect-control-role-refusal", action="store_true")
    args = ap.parse_args()

    base = args.api_base.rstrip("/")
    auth = {"X-Test-Issuer": args.issuer, "X-Test-Subject": args.subject}
    checks: dict[str, object] = {}

    deadline = time.time() + args.timeout
    reachable = False
    while time.time() < deadline:
        status, _ = _request("GET", f"{base}/openapi.json")
        if status == 200:
            reachable = True
            break
        time.sleep(5)
    checks["api_reachable"] = reachable
    if not reachable:
        print(json.dumps({"ok": False, "checks": checks}))
        return 1

    status, _ = _request("GET", f"{base}/health/live")
    checks["liveness"] = status
    if status != 200:
        print(json.dumps({"ok": False, "checks": checks}))
        return 1

    status, text = _request("POST", f"{base}/workspaces", {"name": "deploy-probe"}, auth)
    if args.expect_control_role_refusal:
        refused = status == 503 and json.loads(text).get("code") == "postgresql_control_required"
        print(
            json.dumps(
                {
                    "ok": refused,
                    "scope": "privileged_compose_refusal",
                    "workspace_status": status,
                    "production_acceptance": False,
                }
            )
        )
        return 0 if refused else 1
    checks["db_write_workspace"] = status
    if status != 201:
        print(json.dumps({"ok": False, "checks": checks, "detail": text[:500]}))
        return 1
    workspace_id = json.loads(text)["id"]

    status, text = _request(
        "POST",
        f"{base}/workspaces/{workspace_id}/cases",
        {"title": "deploy probe case", "access_basis": "public records"},
        auth,
    )
    checks["db_write_case"] = status
    if status != 201:
        print(json.dumps({"ok": False, "checks": checks, "detail": text[:500]}))
        return 1
    case_id = json.loads(text)["id"]

    status, text = _request(
        "GET", f"{base}/cases/{case_id}?workspace_id={workspace_id}", None, auth
    )
    checks["db_read_case"] = status
    if status != 200 or json.loads(text).get("id") != case_id:
        print(json.dumps({"ok": False, "checks": checks, "detail": text[:500]}))
        return 1

    print(json.dumps({"ok": True, "checks": checks}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
