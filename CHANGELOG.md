# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/), and the project aims to follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Stage 2 vendor clarifications: `clarify` reads a customer RFQ and lists the
  information still needed (missing, unclear, optional AI suggestions), each
  tied to its RFQ line; `clarify-approve` marks reviewed items approved and
  drafts the buyer email from approved items only.
- `DCS` (DCS / automation system) product category.
- Stage 4 ranking: each vendor in the integrated evaluation now has a weighted
  rank (1, 2, 3, ...) and a price order label (L1, L2, L3, ...), shown in the
  API, the engineering report and the web app.
- Stage 3 vendor offers: `offer-draft` matches the customer requirements
  against the vendor datasheet (CSV or YAML) line by line; `offer-lock` locks
  the reviewed technical scope with a SHA-256 fingerprint; `offer-commercial`
  prices only a locked, unchanged scope and writes a Stage 4 input file;
  `offer-combine` merges several vendors' offers for the comparison statement.

### Changed
- Product code now lives in one `industrial_rfq` package, organised by the four
  workflow stages (`stage1_rfq`, `stage2_clarification`, `stage3_offer`,
  `stage4_evaluation`) plus `shared`, `api` and `platform`.
- The CLI (`industrial-rfq-intelligence`) and API (`industrial-rfq-api`) run
  from `industrial_rfq`; LLM extraction uses a small built-in client configured
  through `INDUSTRIAL_RFQ_LLM_*` environment variables.
- The CLI container image is based on Debian slim instead of Alpine, because
  PyMuPDF 2.x and onnxruntime publish no Alpine wheels. The Trivy container
  audit now fails on HIGH or CRITICAL vulnerabilities that have a released fix.

### Removed
- The legacy `freellmpool` LLM gateway inherited from the original fork: its
  code, tests, integrations, plugins, benchmarks, scripts and gateway-only
  documentation. Release notes for the gateway versions (0.13.0 and earlier)
  remain in the archived fork's history.

## [0.1.0] — 2026-10-06

### Added
- Industrial RFQ Intelligence SaaS foundation: persistent database, multi-tenant
  organizations and users, authenticated API with server-side tenant isolation,
  Alembic migration workflow, document upload/ingestion, and atomic batch
  quotation ingestion.
- Procurement workflow hardening: OWNER-only subscription changes, failed-login
  rate limiting with expired-session pruning, webhook payload-integrity checks,
  and entitlement/usage metering with reconciliation audit runs.
- Auditable CI release gate on Python 3.11–3.14: ruff, strict mypy, full pytest,
  bandit/pip-audit/zizmor security checks, and wheel/sdist install smoke tests.

### Changed
- Production-readiness documentation now distinguishes **Main Green** from **Hosted Production Green**, with an operator deployment runbook covering migrations, readiness, smoke validation, rollback, backup/recovery, and billing boundaries.
- The package now reports a single authoritative version: `pyproject.toml`,
  `industrial_rfq.__version__`, the API metadata, and the release docs all
  report `0.1.0`.
