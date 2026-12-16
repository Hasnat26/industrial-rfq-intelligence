"""Command-line entry point for Industrial RFQ Intelligence."""

from __future__ import annotations

import argparse
import json
import sys
from importlib import metadata
from pathlib import Path

PROG = "industrial-rfq-intelligence"


def _version() -> str:
    try:
        return metadata.version(PROG)
    except metadata.PackageNotFoundError:
        return "0.1.0"


def cmd_industrial_rfq(args: argparse.Namespace) -> int:
    """Run the deterministic industrial RFQ compliance workflow."""
    from .shared.industrial import build_report, load_rfq_input, render_report, write_report
    from .stage4_evaluation.industrial_report import render_engineering_report

    if args.input and args.extract:
        print(f"{PROG} industrial-rfq: use either --input or --extract, not both", file=sys.stderr)
        return 2
    if not args.input and not args.extract:
        print(f"{PROG} industrial-rfq: pass --input or --extract", file=sys.stderr)
        return 2
    if args.input:
        try:
            requirements, vendor_data, commercial_data = load_rfq_input(args.input)
        except ValueError as exc:
            print(f"{PROG} industrial-rfq: {exc}", file=sys.stderr)
            return 2
    else:
        from .shared.industrial import extract_rfq_with_llm
        from .shared.llm_client import LLMClient

        try:
            payload = json.loads(Path(args.extract).read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("extract input must be a JSON object")
            rfq_text = str(payload.get("rfq", "")).strip()
            quotations = payload.get("quotations")
            if not isinstance(quotations, list):
                raise ValueError("extract input requires a quotations array")
            client = LLMClient.from_env()
            requirements, vendor_data, commercial_data = extract_rfq_with_llm(
                client, rfq_text, quotations
            )
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            print(f"{PROG} industrial-rfq: {exc}", file=sys.stderr)
            return 2
    report = build_report(requirements, vendor_data, commercial_data)
    if args.output:
        if args.markdown:
            Path(args.output).write_text(render_engineering_report(report) + "\n", encoding="utf-8")
        else:
            write_report(report, args.output)
        print(f"Wrote report: {args.output}")
        return 0
    if args.markdown:
        print(render_engineering_report(report))
        return 0
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    print(render_report(report))
    return 0


def cmd_industrial_document(args: argparse.Namespace) -> int:
    """Normalize a local engineering document to Markdown."""
    from .shared.document_normalizer import normalize_document
    from .shared.industrial import (
        document_text,
        extract_document_pages,
        extract_document_pages_with_ocr,
    )

    try:
        if args.legacy_pages or args.ocr:
            if args.ocr:
                pages = extract_document_pages_with_ocr(
                    args.file,
                    language=args.ocr_language,
                    min_text_chars=args.ocr_min_text_chars,
                )
            else:
                pages = extract_document_pages(args.file)
            text = document_text(pages)
            result = {"source": str(args.file), "pages": len(pages), "text": text}
            output = text
        else:
            normalized = normalize_document(
                args.file,
                ocr_fallback=not args.no_ocr_fallback,
                ocr_language=args.ocr_language,
                ocr_min_text_chars=args.ocr_min_text_chars,
            )
            result = {
                "source": normalized.source,
                "pages": normalized.page_count,
                "markdown": normalized.markdown,
            }
            output = normalized.markdown
    except ValueError as exc:
        print(f"{PROG} industrial-document: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(output)
    return 0


def cmd_clarify(args: argparse.Namespace) -> int:
    """Stage 2: list what the vendor still needs to know from an RFQ."""
    from .stage2_clarification.clarify import (
        ai_ambiguities,
        build_clarification_report,
        read_rfq_text,
        write_outputs,
    )

    try:
        text = read_rfq_text(args.rfq_file)
        ai_items: list[dict[str, object]] = []
        if args.llm:
            from .shared.llm_client import LLMClient

            ai_items = ai_ambiguities(LLMClient.from_env().ask, text)
        report = build_clarification_report(
            text,
            category=args.category,
            rfq_source=Path(args.rfq_file).name,
            ai_items=ai_items,
        )
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"{PROG} clarify: {exc}", file=sys.stderr)
        return 2
    written = write_outputs(report, args.out_dir)
    blocking = sum(item.blocking for item in report.items)
    print(f"{len(report.items)} clarification items ({blocking} blocking), all drafts")
    for path in written:
        print(f"wrote {path}")
    print("Review the list, then approve items with: clarify-approve <json> --approve C01,C02")
    return 0


def cmd_clarify_approve(args: argparse.Namespace) -> int:
    """Stage 2: mark reviewed items approved and draft the buyer email."""
    from .stage2_clarification.clarify import approve_items, report_from_dict, write_outputs

    source = Path(args.report_json)
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
        report = approve_items(report_from_dict(payload), args.approve.split(","))
    except (ValueError, OSError, TypeError) as exc:
        print(f"{PROG} clarify-approve: {exc}", file=sys.stderr)
        return 2
    if not any(item.approved for item in report.items):
        print(f"{PROG} clarify-approve: no items approved", file=sys.stderr)
        return 2
    for path in write_outputs(report, args.out_dir or source.parent):
        print(f"wrote {path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="Industrial RFQ Intelligence engineering decision-support CLI.",
    )
    parser.add_argument("--version", action="version", version=f"{PROG} {_version()}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_industrial = sub.add_parser(
        "industrial-rfq",
        help="run the evidence-aware industrial RFQ compliance workflow",
    )
    p_industrial.add_argument("--input", help="path to a structured RFQ JSON input file")
    p_industrial.add_argument(
        "--extract", help="path to raw RFQ/quotation JSON for LLM-assisted extraction"
    )
    p_industrial.add_argument(
        "--json", action="store_true", help="emit machine-readable JSON instead of the human-readable report"
    )
    p_industrial.add_argument("--output", help="write the report to a file instead of printing it")
    p_industrial.add_argument(
        "--markdown", action="store_true", help="render the Markdown engineering report"
    )
    p_industrial.set_defaults(func=cmd_industrial_rfq)

    p_document = sub.add_parser(
        "industrial-document",
        help="normalize engineering documents to Markdown with provenance",
    )
    p_document.add_argument("file", help="path to a supported document")
    p_document.add_argument("--json", action="store_true", help="emit normalized metadata as JSON")
    p_document.add_argument(
        "--legacy-pages",
        action="store_true",
        help="use the legacy TXT/Markdown/PDF page extractor instead of MarkItDown",
    )
    p_document.add_argument("--ocr", action="store_true", help="use the legacy local OCR path for sparse/scanned PDF pages")
    p_document.add_argument("--ocr-language", default="eng", help="Tesseract language code (default: eng)")
    p_document.add_argument("--ocr-min-text-chars", type=int, default=20, help="minimum native text length before OCR fallback is skipped")
    p_document.add_argument("--no-ocr-fallback", action="store_true", help="disable automatic Tesseract fallback for scanned PDFs and images")
    p_document.set_defaults(func=cmd_industrial_document, legacy_pages=False)

    p_clarify = sub.add_parser(
        "clarify",
        help="stage 2: list the information a vendor still needs from an RFQ",
    )
    p_clarify.add_argument("rfq_file", help="customer RFQ (TXT, Markdown, PDF, DOCX, ...)")
    p_clarify.add_argument("--category", help="product category key, e.g. MOTOR, VFD, DCS")
    p_clarify.add_argument(
        "--llm", action="store_true", help="add unverified AI ambiguity suggestions via the LLM"
    )
    p_clarify.add_argument("--out-dir", default="clarification", help="output folder")
    p_clarify.set_defaults(func=cmd_clarify)

    p_approve = sub.add_parser(
        "clarify-approve",
        help="stage 2: approve reviewed clarification items and draft the buyer email",
    )
    p_approve.add_argument("report_json", help="clarifications.json written by clarify")
    p_approve.add_argument("--approve", required=True, help="item ids, e.g. C01,C03, or all")
    p_approve.add_argument("--out-dir", help="output folder (default: next to the JSON)")
    p_approve.set_defaults(func=cmd_clarify_approve)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except (EOFError, KeyboardInterrupt):
        print(f"\n{PROG}: cancelled", file=sys.stderr)
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
