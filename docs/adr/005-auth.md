# ADR 005 — Keycloak OIDC Authorization Code + PKCE; app RBAC internal

**Implementation decision:** Keycloak 26.x (local dev realm) for identity;
any OIDC provider in production. App maps `(issuer, subject)` to a local
User; roles/capabilities (workspace_admin, case_lead, investigator, reviewer,
disclosure_reviewer, viewer) enforced in application + PostgreSQL RLS.
Never trust browser-supplied role/workspace IDs.

Alternative: Auth0/Entra ID as hard dependency (rejected: provider lock-in,
private deployment).
