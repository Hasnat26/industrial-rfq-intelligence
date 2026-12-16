# Industrial RFQ Intelligence: Product Vision

## Problem

Industrial plant projects turn a high-level need into a chain of engineering and commercial decisions. Owners must define a complete, reviewable RFQ; vendors must understand it, identify missing information, and submit comparable technical and commercial offers; and the owner must evaluate multiple offers without losing the evidence behind each claim.

Today, this work is often spread across documents, email, and spreadsheets. Industrial RFQ Intelligence is intended to connect both sides of that process in one traceable lifecycle, from the owner's initial requirement through vendor responses and the owner's final human decision.

## Users

- **Plant owner / buyer:** The owner's engineer defines the need, reviews and locks the RFQ, answers vendor questions, configures the comparison criteria, reviews the comparison statement, and makes the procurement decision with the owner's team.
- **Vendor / bidder:** The vendor's engineer reviews the RFQ, prepares and submits clarification questions, drafts a point-by-point technical offer, resolves deviations, locks the technical scope, and only then prepares the commercial offer.

Both users work with engineering documents and explicit review gates. The tool supports their work; it does not replace either party's professional judgment.

## End-to-end RFQ lifecycle

Example: an owner needs a 300 TPD cement mill line. The line's equipment list must be grounded in plant-type templates that engineers have reviewed and approved, not invented freely by an LLM.

```text
Owner requirement
  -> Proposed equipment list and structured RFQ
  -> Owner engineer reviews, asks why/why-not, revises, and locks RFQ
  -> Vendor reviews RFQ and drafts clarification questions
  -> Vendor engineer reviews and submits questions
  -> Owner engineer reviews and approves answers
  -> Vendor drafts point-by-point technical offer and deviations
  -> Vendor engineer reviews and locks technical offer
  -> Vendor enters component prices and issues commercial offer
  -> Owner builds comparison statement and weighted ranking
  -> Owner's team reviews evidence and makes the human decision
```

### Stage 1 — Owner: requirements to RFQ

The owner's engineer enters the plant need, for example, "300 TPD cement mill." The tool proposes an equipment list, key requirements, and a structured RFQ based on engineer-reviewed templates for that plant type. The engineer can ask questions such as "Why this equipment?" or "Why not that option?"; the tool explains its reasoning and revises the proposal over multiple rounds.

**Gate:** The owner's engineer reviews and locks the RFQ. It is not sent to vendors until the owner approves that locked version.

### Stage 2 — Vendor: clarification questions

The vendor loads the locked RFQ. The tool identifies the additional information needed to prepare a complete, compliant offer and drafts a precise clarification list. The vendor engineer reviews and edits the questions before sending them to the owner. The owner's engineer reviews and approves the answers; the approved answers are returned to the vendor as part of the traceable RFQ record.

**Gate:** The vendor engineer approves the question set before submission, and the owner engineer approves the answer set before it is treated as the basis for an offer.

### Stage 3 — Vendor: technical offer, then commercial offer

Using the locked RFQ and approved owner answers, the tool drafts a point-by-point technical offer and a list of compliance statements, deviations, and missing items. The vendor engineer reviews and iterates on the draft.

**Technical gate:** The vendor engineer explicitly locks the technical offer and its scope. The commercial step cannot proceed against an unlocked or silently changed technical scope.

After the technical lock, the vendor enters prices for the included components. The tool generates the commercial offer from that locked scope. The vendor reviews and approves the commercial submission before sending the technical and commercial offer package to the owner.

### Stage 4 — Owner: comparison statement and ranking

The owner loads the received offers, potentially from five to ten vendors. The tool organizes a comparison statement (CS) showing technical compliance, deviations, missing items, and prices. The owner sets the evaluation weights, for example 70% technical and 30% commercial. The intended full workflow computes weighted scores and ranks vendors (1, 2, 3, ...) while also showing the price-only order (L1, L2, L3).

**Gate:** The owner's team reviews the source evidence, deviations, missing items, weighting, scores, and rankings, then makes and records the decision. A score or rank is decision support, not an award or approval.

## Core rules

1. **Human approval at every transition.** Each stage requires the responsible engineer to review and approve or lock its output before it becomes the next stage's input. The tool proposes; people decide.
2. **No autonomous award.** The system never selects a vendor, approves a purchase, or issues an engineering certification by itself.
3. **Evidence for every claim.** Extracted facts and claims retain their source document and page when available. Missing or unsupported information is visibly marked unverified; the system must not guess to fill gaps.
4. **Separate language assistance from engineering judgment.** LLMs read, explain, and draft. Deterministic Python rules handle unit normalization, compliance checks, and scoring. LLM output is not itself proof of compliance.
5. **Engineer-reviewed plant templates.** Stage 1 equipment lists and plant-specific requirement structures must come from templates reviewed by engineers. An LLM may assist within those boundaries but must not invent a plant design.
6. **Preserve revision and decision traceability.** RFQs, questions and answers, technical locks, commercial offers, evidence, and owner decisions should remain connected to their revisions and approvals.

## Current state and roadmap

The current product has an early implementation of **Stage 4** for one equipment family: low-voltage motors and VFDs. It supports RFQ/quotation extraction, technical and commercial comparison inputs, and evidence-backed reporting. A first **Stage 1** slice is also available for MOTOR/VFD packages: an owner can start from the existing product-category parameter template, record the need, review or enter values, create traceable revisions, and lock the RFQ only after mandatory template fields are present. Vendor offers are blocked for these template-workflow packages until the owner locks the RFQ.

This Stage 1 slice is deliberately template-driven and human-reviewed; it does not yet generate plant equipment lists, provide conversational AI explanations/recommendations, or implement an engineer-approved plant-type template registry. Vendor-side clarification workflow and technical-to-commercial offer locks in **Stages 2–3** remain incomplete. The repository also contains limited configurable technical/commercial weighting and integrated-score code; this is prototype functionality, not a complete owner-side CS workflow with the full lifecycle, offer set, and ranking experience described above.

The intended roadmap is:

1. **Current foundation:** Improve the Stage 4 motors/VFD extraction, comparison, evidence, and report workflow; harden and extend the first template-based Stage 1 owner draft/lock slice.
2. **Complete the motor/VFD lifecycle:** Add reviewed template governance and guided owner requirement design, then build vendor clarification (Stage 2) and technical-then-commercial offers (Stage 3).
3. **Complete owner-side CS:** Turn the existing limited score primitives into the complete weighted comparison statement and vendor/price ranking workflow, with human review gates.
4. **Expand to plant lines:** Extend from the motors/VFD equipment family to engineer-reviewed templates and lifecycle workflows for full plant projects, such as a cement mill line.

The Python package still contains code inherited from the upstream `freellmpool` LLM gateway. Separating that legacy gateway implementation from the industrial procurement product is known technical debt; it is not part of the product's user-facing purpose.

## Out of scope

- Autonomous vendor selection, purchase approval, or purchase-order issuance.
- Replacing qualified owner or vendor engineers, legal review, or formal engineering certification.
- Letting an LLM invent plant equipment lists, silently resolve missing information, or declare technical compliance without evidence and deterministic checks.
- Plant control, PLC/DCS programming, or unattended operation of industrial equipment.
- Treating a score or rank as a substitute for review of evidence, deviations, assumptions, and commercial terms.
