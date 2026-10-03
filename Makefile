# CivicTrace stable automation interface (EXECUTION.md §5).
# Agents may change underlying commands but not these targets without an ADR.
SHELL := /bin/sh
.PHONY: bootstrap dev check test test-integration test-e2e eval security demo verify-package clean-room-demo load-test chaos-test backup-restore-drill security-ingestion release-manifest

bootstrap: ## install deps, generate client, validate config
	python -m pip install -U pip
	pip install -e ".[dev]" || pip install -e .
	cd apps/api && python -m pip install -e . || true
	npm install --prefix apps/web || true
	python scripts/validate_config.py
	python scripts/export_openapi.py --out packages/api-client/openapi.json

dev: ## run API + web locally
	uvicorn apps.api.main:app --reload --port 8000 & \
	npm run dev --prefix apps/web

check: ## format, lint, typecheck, migration check, client drift
	ruff check . && ruff format --check .
	mypy civictrace apps/api
	python scripts/check_migrations.py
	python scripts/export_openapi.py --check --out packages/api-client/openapi.json
	cd apps/web && npx tsc --noEmit

test: ## unit tests
	pytest -q

test-integration: ## integration (needs compose services)
	pytest -q -m integration

test-e2e: ## e2e via playwright
	npx playwright test --config apps/web/playwright.config.ts

eval: ## evaluation harness (canonical@v1 dev split)
	python evals/runner.py --dataset canonical@v1 --split dev --mode ci \
		--tasks exact,lexical,semantic,fusion,rerank,router,computation,adversarial

eval-data: ## regenerate golden datasets and verify reproducibility
	python evals/datasets/build_canonical.py --check

# Release tag recorded in evals/datasets/canonical/v1/test_split_runs.json.
# One recorded run per tag; set RELEASE_TAG=vX.Y for a real release
# (empty defaults to "unrecorded"). After a locked run, regenerate the
# dataset witness and commit both files:
#   python evals/datasets/build_canonical.py && git add \
#     evals/datasets/canonical/v1/test_split_runs.json \
#     evals/datasets/canonical/v1/dataset.yaml
# (Deleting the ledger is detectable: make eval-data --check fails when the
# regenerated runs count no longer matches the committed dataset.yaml.)
RELEASE_TAG ?=
eval-release: ## run locked test split (one run per release tag, §9.1)
	python evals/runner.py --dataset canonical@v1 --split test --mode release \
		--release-tag "$(RELEASE_TAG)" \
		--tasks exact,lexical,semantic,fusion,rerank,router,computation,adversarial

security: ## trivy/semgrep/gitleaks/sbom (warn if missing)
	python scripts/security.py

demo: ## canonical quantity-variance workflow (§11) in core profile
	python scripts/demo.py --offline --profile core

clean-room-demo: ## canonical workflow from empty services (both profiles)
	python scripts/demo.py --offline --profile core
	python scripts/demo.py --offline --profile ai

load-test: ## small-team throughput/latency probe (§12.4)
	python scripts/load_test.py --iterations 20 --json-out build/load.json
chaos-test: ## failure-injection drill: kill/retry/outage/partial/gates (§12.5)
	python scripts/chaos_test.py --json-out build/chaos.json
backup-restore-drill: ## backup, simulate loss, restore, re-verify (§12.3)
	python scripts/backup_restore_drill.py --rebuild-demo --package build/canonical.zip --json-out build/restore.json

verify-package: ## verify an export package: make verify-package PACKAGE=build/canonical.zip
	python scripts/verify_package.py --package "$(PACKAGE)"

release-manifest: ## bind demo package + eval reports + chart version into one manifest
	python scripts/gen_release_manifest.py --package build/canonical.zip --out build/release-manifest.json

clean-room-demo: ## canonical workflow from empty services (both profiles)
security-ingestion:
	@echo "security-ingestion: covered by make security in Phase 0"
