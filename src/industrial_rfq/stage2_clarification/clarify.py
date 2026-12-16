"""Stage 2: turn a customer RFQ into a vendor clarification list.

The review is deterministic by default: it checks the RFQ text against the
product category's parameters and a project checklist, and flags lines with
open wording such as "TBD". An optional LLM pass can add ambiguity
suggestions; each one must quote a line that really exists in the RFQ and is
marked as an unverified AI suggestion.

Every item starts as a draft. Only items a person approves reach the final
list and the email draft. Nothing is sent anywhere.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..stage1_rfq.product_categories import ProductCategory, get_product_category
from .checklist import AMBIGUITY_MARKERS, PARAMETER_ALIASES, PROJECT_CHECKLIST

MISSING = "MISSING"
UNCLEAR = "UNCLEAR"
AI_SUGGESTION = "AI_SUGGESTION"

MAX_AMBIGUITY_ITEMS = 15
MAX_AI_ITEMS = 10
TEXT_SUFFIXES = {".txt", ".md", ".markdown"}


@dataclass(frozen=True)
class ClarificationItem:
    """One question the vendor needs answered before pricing the RFQ."""

    id: str
    topic: str
    question: str
    why: str
    status: str
    blocking: bool
    source: str
    rfq_line: str = ""
    approved: bool = False


@dataclass(frozen=True)
class CoveredTopic:
    """A checklist topic the RFQ already covers, with the line that covers it."""

    topic: str
    rfq_line: str


@dataclass(frozen=True)
class ClarificationReport:
    rfq_source: str
    category: str | None
    items: tuple[ClarificationItem, ...]
    covered: tuple[CoveredTopic, ...] = field(default_factory=tuple)
    notes: tuple[str, ...] = field(default_factory=tuple)


def read_rfq_text(path: str | Path) -> str:
    """Read RFQ text from a plain-text file or convert a document to Markdown."""
    document = Path(path)
    if not document.is_file():
        raise ValueError(f"RFQ file not found: {document}")
    if document.suffix.casefold() in TEXT_SUFFIXES:
        return document.read_text(encoding="utf-8", errors="replace")
    from ..shared.document_normalizer import normalize_document

    return normalize_document(document).markdown


def _lines(text: str) -> list[str]:
    return [line.strip(" \t-*#|>") for line in text.splitlines() if line.strip(" \t-*#|>")]


def _alias_pattern(alias: str) -> re.Pattern[str]:
    escaped = re.escape(alias)
    return re.compile(rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])", re.IGNORECASE)


def _find_line(lines: Sequence[str], aliases: Iterable[str]) -> str | None:
    patterns = [_alias_pattern(alias) for alias in aliases]
    for line in lines:
        if any(pattern.search(line) for pattern in patterns):
            return line
    return None


def _ambiguity_marker(line: str) -> str | None:
    for marker in AMBIGUITY_MARKERS:
        if _alias_pattern(marker).search(line):
            return marker
    return None


def _shorten(line: str, limit: int = 200) -> str:
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def build_clarification_report(
    rfq_text: str,
    *,
    category: str | None = None,
    rfq_source: str = "RFQ",
    ai_items: Sequence[dict[str, object]] = (),
) -> ClarificationReport:
    """Build the draft clarification list for one RFQ text."""
    product: ProductCategory | None = None
    notes: list[str] = []
    if category:
        product = get_product_category(category)
        if product is None:
            raise ValueError(f"unknown product category: {category}")
    else:
        notes.append("No product category given; only the project checklist was applied.")

    lines = _lines(rfq_text)
    if not lines:
        raise ValueError("RFQ text is empty")

    drafts: list[tuple[str, str, str, str, bool, str, str]] = []
    covered: list[CoveredTopic] = []
    used_lines: set[str] = set()

    def check(topic: str, question: str, why: str, blocking: bool, aliases: Sequence[str],
              source: str) -> None:
        line = _find_line(lines, aliases)
        if line is None:
            drafts.append((topic, question, why, MISSING, blocking, source, ""))
            return
        marker = _ambiguity_marker(line)
        used_lines.add(line)
        if marker:
            drafts.append(
                (
                    topic,
                    f"{question} The RFQ says {marker!r} here.",
                    why,
                    UNCLEAR,
                    blocking,
                    source,
                    _shorten(line),
                )
            )
            return
        covered.append(CoveredTopic(topic, _shorten(line)))

    if product is not None:
        for parameter in product.parameters:
            aliases = PARAMETER_ALIASES.get(parameter.key, (parameter.label,))
            unit = f" ({parameter.unit})" if parameter.unit else ""
            check(
                f"{product.name}: {parameter.label}",
                f"Please confirm the required {parameter.label.lower()}{unit}.",
                "Mandatory for selecting and pricing the equipment."
                if parameter.mandatory
                else "Affects equipment selection and price.",
                parameter.mandatory,
                aliases,
                "category",
            )

    for item in PROJECT_CHECKLIST:
        check(item.topic, item.question, item.why, item.blocking, item.aliases, "project")

    ambiguity_count = 0
    for line in lines:
        if ambiguity_count >= MAX_AMBIGUITY_ITEMS:
            break
        if line in used_lines:
            continue
        marker = _ambiguity_marker(line)
        if marker is None:
            continue
        ambiguity_count += 1
        used_lines.add(line)
        drafts.append(
            (
                "Open wording in the RFQ",
                f"The RFQ says {marker!r}. Please give the confirmed requirement.",
                "Open wording cannot be priced reliably.",
                UNCLEAR,
                False,
                "wording",
                _shorten(line),
            )
        )

    text_casefold = rfq_text.casefold()
    for raw in list(ai_items)[:MAX_AI_ITEMS]:
        question = str(raw.get("question", "")).strip()
        rfq_line = str(raw.get("rfq_line", "")).strip()
        if not question or not rfq_line or rfq_line.casefold() not in text_casefold:
            continue
        drafts.append(
            (
                str(raw.get("topic", "")).strip() or "AI-flagged ambiguity",
                question,
                str(raw.get("why", "")).strip() or "Flagged by the AI pass; not verified.",
                AI_SUGGESTION,
                False,
                "ai",
                _shorten(rfq_line),
            )
        )

    items = tuple(
        ClarificationItem(
            id=f"C{index:02d}",
            topic=topic,
            question=question,
            why=why,
            status=status,
            blocking=blocking,
            source=source,
            rfq_line=line,
        )
        for index, (topic, question, why, status, blocking, source, line) in enumerate(
            sorted(drafts, key=lambda d: (not d[4], d[5] == "ai")), start=1
        )
    )
    return ClarificationReport(rfq_source, product.key if product else None, items,
                               tuple(covered), tuple(notes))


AI_PROMPT = """You review a customer RFQ for an industrial equipment vendor.
List up to {limit} points that are ambiguous, contradictory or missing and that
the vendor must clarify before pricing. Answer with a JSON array only. Each
element must have: "topic", "question", "why", "rfq_line". "rfq_line" must be
copied exactly from the RFQ text below. Do not invent requirements.

RFQ text:
{text}
"""


def ai_ambiguities(ask: Callable[[str], str], rfq_text: str) -> list[dict[str, object]]:
    """Ask an LLM for ambiguity suggestions and keep only well-formed items."""
    answer = ask(AI_PROMPT.format(limit=MAX_AI_ITEMS, text=rfq_text[:20000]))
    match = re.search(r"\[.*\]", answer, re.DOTALL)
    if not match:
        return []
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict)]


def report_to_dict(report: ClarificationReport) -> dict[str, object]:
    return {
        "stage": 2,
        "rfq_source": report.rfq_source,
        "category": report.category,
        "notes": list(report.notes),
        "items": [asdict(item) for item in report.items],
        "covered": [asdict(item) for item in report.covered],
    }


def report_from_dict(payload: dict[str, object]) -> ClarificationReport:
    items_raw = payload.get("items")
    if not isinstance(items_raw, list):
        raise ValueError("clarification JSON has no items list")
    items = tuple(ClarificationItem(**item) for item in items_raw)
    covered_raw = payload.get("covered")
    notes_raw = payload.get("notes")
    covered = tuple(
        CoveredTopic(**item) for item in (covered_raw if isinstance(covered_raw, list) else [])
    )
    notes = tuple(str(note) for note in (notes_raw if isinstance(notes_raw, list) else []))
    category = payload.get("category")
    return ClarificationReport(
        str(payload.get("rfq_source", "RFQ")),
        str(category) if category else None,
        items,
        covered,
        notes,
    )


def approve_items(report: ClarificationReport, ids: Sequence[str]) -> ClarificationReport:
    """Mark the named items approved. ``all`` approves every item."""
    wanted = {item.strip().upper() for item in ids if item.strip()}
    known = {item.id for item in report.items}
    if "ALL" not in wanted:
        unknown = sorted(wanted - known)
        if unknown:
            raise ValueError(f"unknown item id(s): {', '.join(unknown)}")
    items = tuple(
        ClarificationItem(**{**asdict(item), "approved": "ALL" in wanted or item.id in wanted})
        for item in report.items
    )
    return ClarificationReport(report.rfq_source, report.category, items, report.covered,
                               report.notes)


def render_markdown(report: ClarificationReport) -> str:
    approved = [item for item in report.items if item.approved]
    lines = [
        "# Stage 2 clarification list",
        "",
        f"- RFQ: {report.rfq_source}",
        f"- Product category: {report.category or 'not given'}",
        f"- Items: {len(report.items)} ({sum(i.blocking for i in report.items)} blocking), "
        f"approved: {len(approved)}",
        "",
        "Every item is a draft until a person approves it. AI suggestions are unverified.",
    ]
    for note in report.notes:
        lines += ["", f"> {note}"]
    lines += [
        "",
        "| ID | Topic | Status | Blocking | Approved | Question | RFQ line |",
        "|---|---|---|---|---|---|---|",
    ]
    for item in report.items:
        lines.append(
            "| "
            + " | ".join(
                cell.replace("|", "/")
                for cell in (
                    item.id,
                    item.topic,
                    item.status,
                    "yes" if item.blocking else "no",
                    "yes" if item.approved else "no",
                    item.question,
                    item.rfq_line or "—",
                )
            )
            + " |"
        )
    if report.covered:
        lines += ["", "## Already covered by the RFQ", "", "| Topic | RFQ line |", "|---|---|"]
        lines += [
            f"| {topic.topic.replace('|', '/')} | {topic.rfq_line.replace('|', '/')} |"
            for topic in report.covered
        ]
    return "\n".join(lines) + "\n"


def render_email(report: ClarificationReport) -> str:
    """Draft email to the buyer with the approved items only."""
    approved = [item for item in report.items if item.approved]
    if not approved:
        raise ValueError("no approved items; approve items before drafting the email")
    lines = [
        f"Subject: Clarifications requested for {report.rfq_source}",
        "",
        "Dear Sir/Madam,",
        "",
        "Thank you for the RFQ. To prepare a complete and correct offer, we need the "
        "following points clarified:",
        "",
    ]
    for number, item in enumerate(approved, start=1):
        reference = f" (RFQ: \"{item.rfq_line}\")" if item.rfq_line else ""
        lines.append(f"{number}. {item.topic}: {item.question}{reference}")
    lines += [
        "",
        "Points marked as needed for pricing will be stated as assumptions in our offer "
        "if they remain open.",
        "",
        "Best regards,",
    ]
    return "\n".join(lines) + "\n"


def write_outputs(report: ClarificationReport, out_dir: str | Path) -> list[Path]:
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    written = [folder / "clarifications.json", folder / "clarifications.md"]
    written[0].write_text(
        json.dumps(report_to_dict(report), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    written[1].write_text(render_markdown(report), encoding="utf-8")
    if any(item.approved for item in report.items):
        email = folder / "clarification-email.txt"
        email.write_text(render_email(report), encoding="utf-8")
        written.append(email)
    return written
