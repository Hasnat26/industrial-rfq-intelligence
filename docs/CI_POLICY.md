# CI / release workflow policy

The repository intentionally keeps only product-relevant automation:

- `.github/workflows/ci.yml` — Python validation, tests, type checking, packaging, and Industrial RFQ CLI smoke tests.
- `.github/workflows/codeql.yml` — static security analysis.
- `.github/workflows/security.yml` — dependency/security validation.

Legacy gateway-specific publication and deployment workflows were removed during repository identity cleanup.

The project is currently a portfolio engineering prototype rather than a published MCP/plugin/container distribution. Release automation for those legacy surfaces is deliberately out of scope.

Product CI validates the repository as **Industrial RFQ Intelligence**, implemented in the `industrial_rfq` Python package.
