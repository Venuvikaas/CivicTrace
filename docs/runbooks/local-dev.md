# Runbook: local development

1. `cp .env.example .env`
2. `make bootstrap`
3. `docker compose up --build` (or `make dev` for API+web only)
4. API docs: http://localhost:8000/api/v1/docs
5. Keycloak: http://localhost:8080 (admin/admin, dev only)
6. MinIO: http://localhost:9001
