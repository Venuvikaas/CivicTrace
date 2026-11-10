"""Phase 1 API slice: case shell, IDOR isolation, optimistic concurrency, audit."""

from __future__ import annotations

from civictrace.domain.audit import verify_chain
from tests.conftest import TestingSession, headers_for

A = headers_for("alice")
B = headers_for("bob")


def _bootstrap(client, subject_headers):  # type: ignore[no-untyped-def]
    ws = client.post("/api/v1/workspaces", json={"name": "WS"}, headers=subject_headers).json()
    case = client.post(
        f"/api/v1/workspaces/{ws['id']}/cases",
        json={"title": "Road M-04 claim", "purpose": "demo", "access_basis": "public records"},
        headers=subject_headers,
    ).json()
    return ws, case


def test_case_shell_flow_and_audit_chain(client):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    assert case["status"] == "draft" and case["version_no"] == 1

    # Read returns ETag; patch with If-Match advances version.
    got = client.get(f"/api/v1/cases/{case['id']}?workspace_id={ws['id']}", headers=A)
    assert got.status_code == 200 and got.headers["ETag"] == '"1"'
    patched = client.patch(
        f"/api/v1/cases/{case['id']}?workspace_id={ws['id']}",
        json={"status": "active"},
        headers={**A, "If-Match": '"1"'},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["version_no"] == 2

    # Stale write -> 409 with current version, no state change.
    stale = client.patch(
        f"/api/v1/cases/{case['id']}?workspace_id={ws['id']}",
        json={"title": "stale"},
        headers={**A, "If-Match": '"1"'},
    )
    assert stale.status_code == 409
    assert stale.json()["errors"][0]["current_version"] == 2

    # Missing If-Match -> 428.
    assert (
        client.patch(
            f"/api/v1/cases/{case['id']}?workspace_id={ws['id']}", json={"title": "x"}, headers=A
        ).status_code
        == 428
    )

    # Audit readable by case_lead (holds review); visible slice links contiguously
    # and every hash recomputes (workspace-partitioned chain; slice head links to
    # the workspace.create predecessor outside this case view).
    audit = client.get(f"/api/v1/cases/{case['id']}/audit?workspace_id={ws['id']}", headers=A)
    assert audit.status_code == 200
    items = audit.json()["items"]
    assert {e["action"] for e in items} >= {"case.create", "case.update"}

    for i, e in enumerate(items):
        if i > 0:
            assert e["prev_hash"] == items[i - 1]["hash"], "audit slice linkage broken"
    # Full-workspace chain (including workspace.create predecessor) verifies end to end.
    with TestingSession() as s:
        from civictrace.infrastructure.models_identity import AuditEvent as AE

        rows = s.query(AE).filter_by(workspace_id=ws["id"]).order_by(AE.timestamp, AE.id).all()
    full = [
        {
            "id": r.id,
            "case_id": r.case_id,
            "reason": r.reason,
            "request_id": r.request_id,
            "trace_id": r.trace_id,
            "workspace_id": r.workspace_id,
            "actor": r.actor,
            "action": r.action,
            "object_type": r.object_type,
            "object_id": r.object_id,
            "timestamp": r.timestamp.isoformat(),
            "before": r.before or {},
            "after": r.after or {},
            "prev_hash": r.prev_hash,
            "hash": r.hash,
        }
        for r in rows
    ]
    ok, detail = verify_chain(full, ws["id"])
    assert ok, detail

    # Outbox rows mirror audit events (transactional atomicity).
    with TestingSession() as s:
        from civictrace.infrastructure.models_identity import OutboxEvent as OE

        outbox = s.query(OE).all()
    actions = {e["action"] for e in audit.json()["items"]}
    assert actions >= {"case.create", "case.update"}
    assert len(outbox) >= len(audit.json()["items"])


def test_cross_case_idor_returns_404(client):  # type: ignore[no-untyped-def]
    ws, case = _bootstrap(client, A)
    # Bob has no membership: reads, writes, audit all 404 (no existence leak).
    assert (
        client.get(f"/api/v1/cases/{case['id']}?workspace_id={ws['id']}", headers=B).status_code
        == 404
    )
    assert (
        client.patch(
            f"/api/v1/cases/{case['id']}?workspace_id={ws['id']}",
            json={"title": "hijack"},
            headers={**B, "If-Match": '"1"'},
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/cases/{case['id']}/audit?workspace_id={ws['id']}", headers=B
        ).status_code
        == 404
    )
    # Unauthorized workspace enumeration is an explicit denial, not corpus absence.
    assert client.get(f"/api/v1/workspaces/{ws['id']}/cases", headers=B).status_code == 404


def test_revoked_membership_loses_access_and_viewer_is_gated(client):  # type: ignore[no-untyped-def]
    from civictrace.infrastructure.models_identity import User

    ws, case = _bootstrap(client, A)
    with TestingSession() as s:
        bob = s.query(User).filter_by(subject="bob").one()
        bob_id = bob.id
    # Invite Bob as viewer, active.
    r = client.post(
        f"/api/v1/cases/{case['id']}/members?workspace_id={ws['id']}",
        json={"user_id": bob_id, "role": "viewer", "status": "active"},
        headers=A,
    )
    assert r.status_code == 201, r.text
    # Viewer reads but cannot write (403) nor read audit (403: lacks review).
    assert (
        client.get(f"/api/v1/cases/{case['id']}?workspace_id={ws['id']}", headers=B).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/v1/cases/{case['id']}?workspace_id={ws['id']}",
            json={"title": "viewer edit"},
            headers={**B, "If-Match": '"2"'},
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/cases/{case['id']}/audit?workspace_id={ws['id']}", headers=B
        ).status_code
        == 403
    )
    # Non-manager (Bob) cannot grant membership.
    assert client.post(
        f"/api/v1/cases/{case['id']}/members?workspace_id={ws['id']}",
        json={"user_id": bob_id, "role": "viewer", "status": "active"},
        headers=B,
    ).status_code in (403, 404)
    # Revoke: Bob is back to 404 on reads.
    r = client.post(
        f"/api/v1/cases/{case['id']}/members?workspace_id={ws['id']}",
        json={"user_id": bob_id, "role": "viewer", "status": "revoked"},
        headers=A,
    )
    assert r.status_code == 201, r.text
    assert (
        client.get(f"/api/v1/cases/{case['id']}?workspace_id={ws['id']}", headers=B).status_code
        == 404
    )


def test_workspace_isolation_between_tenants(client):  # type: ignore[no-untyped-def]
    ws_a, _ = _bootstrap(client, A)
    ws_b, _ = _bootstrap(client, B)
    assert ws_a["id"] != ws_b["id"]
    # Alice cannot list Bob's workspace cases (she has no membership there).
    assert client.get(f"/api/v1/workspaces/{ws_b['id']}/cases", headers=A).status_code == 404
