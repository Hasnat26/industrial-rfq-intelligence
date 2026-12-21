<h1 align="center">Industrial RFQ Intelligence</h1>

<p align="center">
  <strong>Human-in-the-loop RFQ lifecycle tool for industrial plant projects: owner RFQ, vendor clarifications, technical and commercial offers, and weighted bid comparison. Evidence for every claim, human approval at every stage.</strong>
</p>

<p align="center">
  <a href="https://github.com/Hasnat26/industrial-rfq-intelligence/actions/workflows/ci.yml"><img src="https://github.com/Hasnat26/industrial-rfq-intelligence/actions/workflows/ci.yml/badge.svg?branch=main" alt="ci.yml"></a>
  <a href="https://github.com/Hasnat26/industrial-rfq-intelligence/actions/workflows/codeql.yml"><img src="https://github.com/Hasnat26/industrial-rfq-intelligence/actions/workflows/codeql.yml/badge.svg?branch=main" alt="codeql.yml"></a>
  <a href="https://github.com/Hasnat26/industrial-rfq-intelligence/actions/workflows/security.yml"><img src="https://github.com/Hasnat26/industrial-rfq-intelligence/actions/workflows/security.yml/badge.svg?branch=main" alt="security.yml"></a>
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/License-MIT-61dfc1" alt="MIT License">
</p>

<p align="center">
  <a href="#the-four-stages">Four stages</a> ·
  <a href="#example">Quick start</a> ·
  <a href="#evidence-first-design">Evidence</a> ·
  <a href="#technical-architecture">Architecture</a> ·
  <a href="#repository-structure">Structure</a> ·
  <a href="#development">Development</a>
</p>

<p align="center">
  <img src="docs/industrial-rfq-banner.svg" alt="Industrial RFQ Intelligence: from RFQ and vendor offers through evidence extraction and deterministic comparison to engineer review" width="100%">
</p>

Industrial RFQ Intelligence is an end-to-end, human-in-the-loop RFQ lifecycle tool for industrial plant projects, designed for both plant-owner engineering teams and vendor engineers. It is intended to take an owner from a plant need, such as a 300 TPD cement mill line, through reviewed equipment templates and a locked RFQ, then support vendor clarifications, technical offer review and lock, commercial pricing, and the owner's comparison statement. AI helps explain requirements and draft structured documents; deterministic Python rules handle unit normalization, compliance checks, and scoring, with document-and-page sources shown for claims and unsupported items left unverified. People approve each stage: the tool proposes and explains, but never selects a vendor or approves a purchase.

## The four stages

The tool is organised as four stages. Each stage can be started on its own: a user who already has the stage's input does not need to run the stages before it. Every stage ends with a human approval; the tool proposes and explains, and a person decides.

| Stage | Who uses it | Input | Output | Status |
|---|---|---|---|---|
| 1. RFQ | Plant owner | A plant need, e.g. a 300 TPD cement mill line, or requirement lines | A reviewed, locked RFQ | Partial |
| 2. Clarifications | Vendor | The customer's RFQ | The list of information still needed before an offer can be made | First version (CLI) |
| 3. Offers | Vendor | Full requirements, or a locked technical offer | A technical offer, or a commercial offer built on the locked technical offer | Planned |
| 4. Comparison | Plant owner | Technical and commercial offers from several vendors | A weighted comparison statement with an L1 / L2 / L3 ranking | Working |

### Stage 1: owner requirement to RFQ

- **Input:** requirement lines for an equipment category (motors and VFDs today).
- **Output:** an RFQ document, a list of mandatory parameters that are still missing, and an owner RFQ lock.
- **Approval:** the owner reviews the draft and locks it; vendor offers are accepted only against a locked RFQ.
- **Available today:** category templates with mandatory parameters, RFQ draft, revisions and lock (web/API flow).
- **Planned:** expanding a high-level need, such as a 300 TPD cement line, into a full requirement list.
- **Code:** `src/industrial_rfq/stage1_rfq/`, API routes in `src/industrial_rfq/api/app.py`.

### Stage 2: vendor clarifications

- **Input:** a customer RFQ as TXT, Markdown, PDF, Word or another document that `shared/` can read, plus an optional product category (`MOTOR`, `VFD`, `PLC`, `INSTRUMENTATION`, `VALVE`, `SWITCHGEAR`, `DCS`).
- **Output:** a numbered clarification list (`C01`, `C02`, ...) in Markdown and JSON. Each item says what is asked, why it matters, whether it blocks pricing, and the RFQ line it comes from. Items are `MISSING` (not found), `UNCLEAR` (found with open wording such as "TBD" or "as per site"), or `AI_SUGGESTION` (optional LLM pass, kept only when it quotes a real RFQ line, always unverified). Topics the RFQ already covers are listed with their evidence line.
- **Checks:** the category's parameters plus a project checklist: scope limits, standards, delivery terms, schedule, FAT/SAT, documentation, site conditions, warranty, payment terms and liquidated damages.
- **Approval:** every item starts as a draft. The vendor engineer approves items by ID; only approved items go into the buyer email draft. Nothing is sent.
- **Code:** `src/industrial_rfq/stage2_clarification/`.

~~~bash
industrial-rfq-intelligence clarify customer-rfq.pdf --category DCS --out-dir clarification
industrial-rfq-intelligence clarify-approve clarification/clarifications.json --approve C01,C02,C05
~~~

Add `--llm` to `clarify` for AI ambiguity suggestions (needs the `INDUSTRIAL_RFQ_LLM_*` settings).

### Stage 3: technical and commercial offers

- **Input:** customer requirements (JSON, CSV or YAML: `tag,parameter,required`), the vendor's own datasheet (CSV or YAML: `parameter,value` plus optional `tag,evidence,compliance,remark`), and optionally the Stage 2 `clarifications.json`.
- **Output:** a line-by-line technical offer where each requirement is COMPLIES, DEVIATION, NOT_OFFERED or NEEDS_INPUT; then a commercial offer (price list, currency, delivery terms, lead time, warranty, payment, validity, exclusions, deviations) and a `stage4_offer.json` that Stage 4 reads directly.
- **Approval:** COMPLIES is set only from a datasheet value. `offer-lock` refuses while any line needs input and stores a SHA-256 fingerprint of the scope; `offer-commercial` refuses an unlocked offer or one whose scope changed after the lock. The commercial offer stays a draft until the vendor releases it.
- **Status:** available (CLI).
- **Code:** `src/industrial_rfq/stage3_offer/`.

~~~bash
industrial-rfq-intelligence offer-draft requirements.csv --datasheet datasheet.csv --vendor "Vendor A" --clarifications clarification/clarifications.json
industrial-rfq-intelligence offer-lock offer/technical_offer.json --by "Engineer name"
industrial-rfq-intelligence offer-commercial offer/technical_offer.json --prices prices.csv --currency USD --incoterms "CIF Chattogram" --lead-time "16 weeks" --warranty "18 months" --payment "30% advance, 70% against documents" --validity "90 days"
industrial-rfq-intelligence offer-combine vendorA/stage4_offer.json vendorB/stage4_offer.json --output stage4_input.json
~~~

### Stage 4: comparison statement and ranking

- **Input:** technical and commercial offers from several vendors against the same requirements.
- **Output:** a technical compliance matrix (`COMPLIANT`, `DEVIATION`, `UNVERIFIED`), owner clarification requests for gaps, a commercial comparison, a weighted technical/commercial score (70/30 by default, configurable), an evidence register and an engineering report.
- **Approval:** results end at `READY_FOR_HUMAN_SELECTION`; the tool never selects a vendor.
- **Available today:** all of the above; the file-based CLI runs this stage on its own (see [Example](#example)).
- **Ranking:** every vendor gets a weighted rank (1, 2, 3, ... by integrated score) and a price order label (L1 = lowest quoted price, then L2, L3, ...). Equal values share a rank or label. A vendor gets no L-label when its price is missing or prices are not in one currency, and the reason is shown. Both are decision support only.
- **Code:** `src/industrial_rfq/stage4_evaluation/`.

See the [Product Vision](docs/PRODUCT_VISION.md) for users, approval gates and roadmap.

## Evidence-first design

Important claims are associated with evidence and a claim status:

- `VERIFIED`
- `PARTIALLY VERIFIED`
- `UNVERIFIED`
- `INFERENCE`
- `ASSUMPTION`
- `CONTRADICTED`

The workflow is designed so that unsupported information remains visible for engineering review rather than silently becoming an accepted fact.

**Claim-status rule:** if `claim_status` is omitted from structured vendor or commercial input, it defaults to `UNVERIFIED`. A claim is `VERIFIED` only when the input explicitly marks it as verified; the built-in demo dataset uses explicit `VERIFIED` statuses. This prevents missing provenance metadata from being silently treated as verified evidence.
If an evidence field is omitted or empty, the claim is accepted structurally but is forced to `UNVERIFIED` and therefore requires review. The same rule applies to technical vendor claims and commercial claims.
If multiple quotation claims for the same vendor/parameter materially conflict, the compliance row is forced to `UNVERIFIED`, the claim status becomes `CONTRADICTED`, and the conflicting evidence/value references are retained for engineer review. A contradictory claim is never treated as compliant.

For document-based extraction, source and page markers are preserved so an extracted vendor value can be traced back to the originating document page.

### Review obligation accounting

`summary.claims_requiring_review` counts unique claims flagged for attention by either the technical matrix or the evidence register. Every matrix row surfaced in `review_actions` contributes, including a `VERIFIED` claim whose offered value is a `DEVIATION` from the requirement. Missing fields and combined contradictory claims are counted from the matrix; evidence-register entries marked `review_required == YES` are also counted, with technical claims deduplicated by vendor and normalized field. The metric therefore is not limited to unverified evidence and may exceed the number of technical `review_actions` when commercial evidence-register claims also require review.

## Example

The included sample demonstrates a two-vendor motor evaluation.

~~~bash
industrial-rfq-intelligence industrial-rfq \
  --input examples/industrial_rfq/sample_input.json \
  --markdown
~~~

The sample report contains:

- engineering requirements
- vendor-by-vendor compliance
- technical deviation identification
- commercial information
- evidence references
- engineer review actions
- workflow controls and limitations

A machine-readable JSON result is also supported:

~~~bash
industrial-rfq-intelligence industrial-rfq \
  --input examples/industrial_rfq/sample_input.json \
  --json
~~~

## LLM-assisted extraction

Raw RFQ and quotation text can be passed through the grounded extraction boundary:

~~~bash
industrial-rfq-intelligence industrial-rfq \
  --extract examples/industrial_rfq/raw_input.json
~~~

The extraction layer is constrained to explicitly stated engineering facts and evidence. It does not calculate compliance or make procurement decisions.

## Document ingestion

The canonical document-normalization layer uses Microsoft's MIT-licensed MarkItDown package to convert supported source documents into Markdown before engineering extraction. PDF pages are normalized independently so the resulting Markdown retains explicit page markers; TXT/Markdown, Word, PowerPoint, Excel, and image inputs can enter through the same normalization boundary.

~~~python
from industrial_rfq.shared.document_normalizer import normalize_document

normalized = normalize_document("specification.pdf")
print(normalized.markdown)
~~~

The RFQ document-to-LLM ingestion path uses this Markdown normalization layer by default. MarkItDown handles the canonical document parsing/rendering, while sparse/scanned PDF pages and standalone document images automatically fall back to local Tesseract OCR. PDF page markers remain explicit, so OCR-derived claims retain page provenance. Install the package with the `ocr` dependencies and a Tesseract runtime in deployments that process scanned documents. The legacy page extractor remains available as an explicit compatibility fallback.

## Engineering report

The report renderer provides a recruiter- and engineer-readable Markdown output containing:

1. Executive summary
2. Technical compliance matrix
3. Commercial information
4. Evidence register
5. Engineer review actions
6. Controls and limitations

Example:

\`examples/industrial_rfq/sample_report.md\`

## What this is NOT

This project is not:

- an autonomous procurement system;
- an engineering certification or approval system;
- a PLC/DCS programming or control system;
- an unattended plant-operation system;
- a replacement for qualified engineering review;
- a system that should make production purchasing decisions without human approval.

Commercial information and prototype integrated scores are presented for review; they do not select a procurement winner. A complete owner-facing comparison statement and ranking workflow remains planned.

## Technical architecture

### System and evidence flow

```mermaid
flowchart TD
    Docs["RFQs · specifications · vendor offers"] --> Normalize["Document normalization / OCR"]
    Normalize --> Extract["Optional grounded LLM extraction"]
    Normalize --> Structured["Structured engineering inputs"]
    Extract --> Structured
    Structured --> Rules["Deterministic validation and normalization"]
    Rules --> Compare["Compliance and weighted comparison"]
    Structured --> Evidence["Evidence register · source and page"]
    Compare --> Report["Engineering report"]
    Evidence --> Report
    Report --> Review["Engineer review and decision"]

    classDef input fill:#0e7490,stroke:#67e8f9,color:#ffffff
    classDef engine fill:#166534,stroke:#86efac,color:#ffffff
    classDef evidence fill:#6b21a8,stroke:#d8b4fe,color:#ffffff
    classDef human fill:#92400e,stroke:#fcd34d,color:#ffffff
    class Docs,Normalize input
    class Extract,Structured,Rules,Compare engine
    class Evidence,Report evidence
    class Review human
```

The diagram shows the comparison and evidence pipeline. Stage 1 is partial, Stage 2 has a CLI implementation, Stage 3 is planned, and Stage 4 provides decision support. The tool never selects a vendor or approves a purchase.


The implementation separates three responsibilities:

**AI / LLM layer**
- grounded reading
- extraction of explicitly stated facts
- structured output generation

**Deterministic engineering layer**
- schema validation
- parameter normalization
- unit normalization
- requirement/vendor comparison
- compliance classification

**Evidence/reporting layer**
- source and page provenance
- claim-status tracking
- review flags
- structured engineering report

This separation is central to the project's reliability model: generative output is not treated as the final engineering decision.

## Repository structure

~~~text
src/industrial_rfq/
├── shared/              data model, evidence, document reading, review workflow
├── stage1_rfq/          Stage 1: requirement templates for the owner RFQ
├── stage2_clarification/  Stage 2: vendor clarification list
├── stage3_offer/        Stage 3: technical offer, lock, commercial offer
├── stage4_evaluation/   Stage 4: comparison, scoring, decision support, reports
├── api/                 web app, database, authentication
└── platform/            features outside the four stages: plans, billing, lifecycle, assets, memory
examples/industrial_rfq/ sample inputs and reports
tests/
docs/
~~~

## Development

Python 3.11+.

Install development dependencies:

~~~bash
python -m pip install -e ".[dev]"
~~~

Run the test suite:

~~~bash
pytest
~~~

Run linting:

~~~bash
ruff check .
~~~

Run type checking:

~~~bash
mypy src
~~~

Actual local test execution should be treated separately from repository configuration; CI status should be verified from GitHub Actions for each pushed revision.

## License

MIT
