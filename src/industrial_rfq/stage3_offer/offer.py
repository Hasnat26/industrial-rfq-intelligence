"""Stage 3: vendor technical offer, technical lock, then commercial offer.

The flow has three steps, each with a human gate:

1. ``build_technical_offer`` matches the customer requirements against the
   vendor's own datasheet (CSV or YAML). Every requirement gets one status:
   COMPLIES, DEVIATION, NOT_OFFERED or NEEDS_INPUT. The tool never marks a line
   COMPLIES without a value from the vendor's datasheet.
2. ``lock_technical_offer`` is the vendor engineer's technical lock. It refuses
   while any line still needs input and stores a SHA-256 fingerprint of the
   locked scope.
3. ``build_commercial_offer`` prices the locked scope. It refuses an unlocked
   offer or one whose scope no longer matches the fingerprint.

The commercial step also writes a Stage 4 input file, so the offer can go
straight into the owner's comparison statement. Nothing is sent anywhere.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..shared.industrial import (
    RFQ_SCHEMA_VERSION,
    Requirement,
    _normalise_parameter,
    _values_match,
)

COMPLIES = "COMPLIES"
DEVIATION = "DEVIATION"
NOT_OFFERED = "NOT_OFFERED"
NEEDS_INPUT = "NEEDS_INPUT"
LINE_STATUSES = (COMPLIES, DEVIATION, NOT_OFFERED, NEEDS_INPUT)
DECLARABLE = (COMPLIES, DEVIATION, NOT_OFFERED)

BASIS_MATCHED = "values match"
BASIS_DIFFER = "values differ"
BASIS_DECLARED = "vendor declared"
BASIS_DECLARED_UNCONFIRMED = "vendor declared; tool comparison does not confirm"
BASIS_MISSING = "no datasheet value"

NOT_OFFERED_WORDS = {"not offered", "not in scope", "excluded", "n/a", "na"}


@dataclass(frozen=True)
class DatasheetRow:
    """One line of the vendor's own product data."""

    parameter: str
    value: str
    tag: str = ""
    evidence: str = ""
    compliance: str = ""
    remark: str = ""


@dataclass(frozen=True)
class OfferLine:
    tag: str
    parameter: str
    required: str
    offered: str
    status: str
    basis: str
    evidence: str = ""
    remark: str = ""


@dataclass(frozen=True)
class TechnicalOffer:
    vendor: str
    lines: tuple[OfferLine, ...]
    extra_items: tuple[DatasheetRow, ...] = field(default_factory=tuple)
    open_clarifications: tuple[str, ...] = field(default_factory=tuple)
    locked: bool = False
    locked_by: str = ""
    scope_hash: str = ""


@dataclass(frozen=True)
class PriceItem:
    item: str
    description: str
    quantity: Decimal
    unit_price: Decimal

    @property
    def amount(self) -> Decimal:
        return self.quantity * self.unit_price


@dataclass(frozen=True)
class CommercialTerms:
    currency: str
    incoterms: str
    lead_time: str
    warranty: str
    payment_terms: str
    validity: str


@dataclass(frozen=True)
class CommercialOffer:
    vendor: str
    scope_hash: str
    items: tuple[PriceItem, ...]
    terms: CommercialTerms
    exclusions: tuple[str, ...] = field(default_factory=tuple)
    deviations: tuple[str, ...] = field(default_factory=tuple)
    open_clarifications: tuple[str, ...] = field(default_factory=tuple)

    @property
    def total(self) -> Decimal:
        return sum((item.amount for item in self.items), Decimal("0"))


# ---------------------------------------------------------------- reading inputs


def _read_table(path: str | Path) -> list[dict[str, str]]:
    """Read a CSV or YAML file into a list of string dictionaries."""
    source = Path(path)
    if not source.is_file():
        raise ValueError(f"file not found: {source}")
    suffix = source.suffix.casefold()
    text = source.read_text(encoding="utf-8-sig")
    if suffix == ".csv":
        reader = csv.DictReader(io.StringIO(text))
        rows = [
            {str(key).strip().casefold(): (value or "").strip() for key, value in row.items() if key}
            for row in reader
        ]
    elif suffix in {".yaml", ".yml"}:
        try:
            import yaml  # type: ignore[import-untyped]
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise ValueError("YAML files need PyYAML; install it or use CSV") from exc
        data = yaml.safe_load(text)
        if isinstance(data, dict):
            data = next((value for value in data.values() if isinstance(value, list)), None)
        if not isinstance(data, list):
            raise ValueError(f"{source.name}: YAML must be a list of rows")
        rows = []
        for entry in data:
            if not isinstance(entry, dict):
                raise ValueError(f"{source.name}: every YAML row must be a mapping")
            rows.append(
                {
                    str(key).strip().casefold(): "" if value is None else str(value).strip()
                    for key, value in entry.items()
                }
            )
    else:
        raise ValueError(f"{source.name}: use a .csv, .yaml or .yml file")
    rows = [row for row in rows if any(row.values())]
    if not rows:
        raise ValueError(f"{source.name}: no rows")
    return rows


def load_requirements(path: str | Path) -> list[Requirement]:
    """Load requirements from a Stage 4 style JSON file or a tag,parameter,required table."""
    source = Path(path)
    if source.suffix.casefold() == ".json":
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"cannot read requirements JSON {source}: {exc}") from exc
        raw = payload.get("requirements") if isinstance(payload, dict) else payload
        if not isinstance(raw, list):
            raise ValueError("requirements JSON needs a 'requirements' list")
        rows = [
            {str(k).casefold(): str(v).strip() for k, v in item.items()}
            for item in raw
            if isinstance(item, dict)
        ]
    else:
        rows = _read_table(source)
    requirements: list[Requirement] = []
    seen: set[str] = set()
    for index, row in enumerate(rows, start=1):
        tag, parameter, required = (row.get(key, "") for key in ("tag", "parameter", "required"))
        if not (tag and parameter and required):
            raise ValueError(f"requirement row {index} needs tag, parameter and required")
        if tag.casefold() in seen:
            raise ValueError(f"duplicate requirement tag: {tag}")
        seen.add(tag.casefold())
        requirements.append(Requirement(tag, parameter, required))
    if not requirements:
        raise ValueError("no requirements")
    return requirements


def load_datasheet(path: str | Path) -> list[DatasheetRow]:
    rows: list[DatasheetRow] = []
    for index, row in enumerate(_read_table(path), start=1):
        parameter = row.get("parameter", "")
        tag = row.get("tag", "")
        if not parameter and not tag:
            raise ValueError(f"datasheet row {index} needs a parameter or a tag")
        compliance = row.get("compliance", "").upper().replace(" ", "_")
        if compliance and compliance not in DECLARABLE:
            raise ValueError(
                f"datasheet row {index}: compliance must be one of {', '.join(DECLARABLE)}"
            )
        rows.append(
            DatasheetRow(
                parameter=parameter,
                value=row.get("value", ""),
                tag=tag,
                evidence=row.get("evidence", ""),
                compliance=compliance,
                remark=row.get("remark", ""),
            )
        )
    return rows


def load_approved_clarifications(path: str | Path) -> list[str]:
    """Return the approved Stage 2 questions, which stay open until the owner answers."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise ValueError("clarification JSON has no items list")
    return [
        f"{item.get('id', '')} {item.get('topic', '')}: {item.get('question', '')}".strip()
        for item in items
        if isinstance(item, dict) and item.get("approved")
    ]


def load_price_items(path: str | Path) -> list[PriceItem]:
    items: list[PriceItem] = []
    for index, row in enumerate(_read_table(path), start=1):
        name = row.get("item", "")
        if not name:
            raise ValueError(f"price row {index} needs an item")
        try:
            unit_price = Decimal(row.get("unit_price", "").replace(",", ""))
            quantity = Decimal((row.get("quantity", "") or "1").replace(",", ""))
        except InvalidOperation as exc:
            raise ValueError(f"price row {index}: unit_price and quantity must be numbers") from exc
        if unit_price < 0 or quantity <= 0:
            raise ValueError(f"price row {index}: unit_price must be >= 0 and quantity > 0")
        items.append(PriceItem(name, row.get("description", ""), quantity, unit_price))
    return items


# ---------------------------------------------------------------- technical offer


def _find_row(requirement: Requirement, rows: Sequence[DatasheetRow]) -> DatasheetRow | None:
    for row in rows:
        if row.tag and row.tag.casefold() == requirement.tag.casefold():
            return row
    wanted = _normalise_parameter(requirement.parameter)
    for row in rows:
        if not row.tag and row.parameter and _normalise_parameter(row.parameter) == wanted:
            return row
    return None


def _line_for(requirement: Requirement, row: DatasheetRow | None) -> OfferLine:
    base = {"tag": requirement.tag, "parameter": requirement.parameter, "required": requirement.required}
    if row is None:
        return OfferLine(**base, offered="", status=NEEDS_INPUT, basis=BASIS_MISSING)
    extra = {"evidence": row.evidence, "remark": row.remark}
    if row.compliance == NOT_OFFERED or row.value.casefold() in NOT_OFFERED_WORDS:
        return OfferLine(**base, offered="Not offered", status=NOT_OFFERED, basis=BASIS_DECLARED,
                         **extra)
    if not row.value:
        return OfferLine(**base, offered="", status=NEEDS_INPUT, basis=BASIS_MISSING, **extra)
    matched = _values_match(requirement.required, row.value, requirement.parameter)
    if row.compliance == DEVIATION:
        return OfferLine(**base, offered=row.value, status=DEVIATION, basis=BASIS_DECLARED, **extra)
    if row.compliance == COMPLIES:
        basis = BASIS_DECLARED if matched else BASIS_DECLARED_UNCONFIRMED
        return OfferLine(**base, offered=row.value, status=COMPLIES, basis=basis, **extra)
    status, basis = (COMPLIES, BASIS_MATCHED) if matched else (DEVIATION, BASIS_DIFFER)
    return OfferLine(**base, offered=row.value, status=status, basis=basis, **extra)


def build_technical_offer(
    vendor: str,
    requirements: Sequence[Requirement],
    datasheet: Sequence[DatasheetRow],
    open_clarifications: Sequence[str] = (),
) -> TechnicalOffer:
    """Draft the point-by-point technical offer for one vendor."""
    vendor = vendor.strip()
    if not vendor:
        raise ValueError("vendor name is required")
    lines = []
    used: set[int] = set()
    for requirement in requirements:
        row = _find_row(requirement, datasheet)
        if row is not None:
            used.add(id(row))
        lines.append(_line_for(requirement, row))
    extra = tuple(row for row in datasheet if id(row) not in used)
    return TechnicalOffer(vendor, tuple(lines), extra, tuple(open_clarifications))


def scope_hash(offer: TechnicalOffer) -> str:
    """Fingerprint of the technical scope: vendor, every line and the open points."""
    canonical = json.dumps(
        {
            "vendor": offer.vendor,
            "lines": [asdict(line) for line in offer.lines],
            "open_clarifications": list(offer.open_clarifications),
        },
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def lock_technical_offer(offer: TechnicalOffer, locked_by: str) -> TechnicalOffer:
    """Vendor engineer's technical lock."""
    if offer.locked:
        raise ValueError("technical offer is already locked")
    if not locked_by.strip():
        raise ValueError("name the person locking the offer (--by)")
    open_lines = [line.tag for line in offer.lines if line.status == NEEDS_INPUT]
    if open_lines:
        raise ValueError(
            "cannot lock: these lines still need input: " + ", ".join(open_lines)
            + ". Give a value or mark them NOT_OFFERED in the datasheet."
        )
    return TechnicalOffer(
        offer.vendor,
        offer.lines,
        offer.extra_items,
        offer.open_clarifications,
        locked=True,
        locked_by=locked_by.strip(),
        scope_hash=scope_hash(offer),
    )


def verify_lock(offer: TechnicalOffer) -> None:
    if not offer.locked:
        raise ValueError("technical offer is not locked; run offer-lock first")
    if scope_hash(offer) != offer.scope_hash:
        raise ValueError(
            "technical scope changed after the lock (fingerprint mismatch); "
            "draft and lock the technical offer again"
        )


def technical_to_dict(offer: TechnicalOffer) -> dict[str, object]:
    return {
        "stage": 3,
        "kind": "technical_offer",
        "vendor": offer.vendor,
        "locked": offer.locked,
        "locked_by": offer.locked_by,
        "scope_hash": offer.scope_hash,
        "open_clarifications": list(offer.open_clarifications),
        "lines": [asdict(line) for line in offer.lines],
        "extra_items": [asdict(row) for row in offer.extra_items],
    }


def technical_from_dict(payload: dict[str, object]) -> TechnicalOffer:
    if payload.get("kind") != "technical_offer":
        raise ValueError("not a Stage 3 technical offer JSON")
    raw_lines = payload.get("lines")
    if not isinstance(raw_lines, list):
        raise ValueError("technical offer JSON has no lines list")
    lines = tuple(OfferLine(**line) for line in raw_lines)
    for line in lines:
        if line.status not in LINE_STATUSES:
            raise ValueError(f"line {line.tag}: unknown status {line.status!r}")
    extra_raw = payload.get("extra_items")
    clar_raw = payload.get("open_clarifications")
    return TechnicalOffer(
        vendor=str(payload.get("vendor", "")),
        lines=lines,
        extra_items=tuple(DatasheetRow(**row) for row in (extra_raw if isinstance(extra_raw, list) else [])),
        open_clarifications=tuple(str(c) for c in (clar_raw if isinstance(clar_raw, list) else [])),
        locked=bool(payload.get("locked")),
        locked_by=str(payload.get("locked_by", "")),
        scope_hash=str(payload.get("scope_hash", "")),
    )


def _cell(text: str) -> str:
    return (text or "—").replace("|", "/").replace("\n", " ")


def render_technical_markdown(offer: TechnicalOffer) -> str:
    counts = {status: sum(line.status == status for line in offer.lines) for status in LINE_STATUSES}
    state = f"LOCKED by {offer.locked_by} (scope {offer.scope_hash[:12]})" if offer.locked else "DRAFT"
    out = [
        f"# Stage 3 technical offer: {offer.vendor}",
        "",
        f"- Status: {state}",
        "- Lines: " + ", ".join(f"{status} {count}" for status, count in counts.items()),
        "",
        "COMPLIES is set only from the vendor's own datasheet value. "
        "Lines marked 'vendor declared; tool comparison does not confirm' need a reviewer's check.",
        "",
        "| Tag | Parameter | Required | Offered | Status | Basis | Evidence | Remark |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for line in offer.lines:
        out.append(
            "| " + " | ".join(
                _cell(value) for value in (
                    line.tag, line.parameter, line.required, line.offered, line.status,
                    line.basis, line.evidence, line.remark,
                )
            ) + " |"
        )
    if offer.extra_items:
        out += ["", "## Datasheet items not linked to a requirement", "",
                "| Parameter | Value | Remark |", "|---|---|---|"]
        out += [f"| {_cell(r.parameter or r.tag)} | {_cell(r.value)} | {_cell(r.remark)} |"
                for r in offer.extra_items]
    if offer.open_clarifications:
        out += ["", "## Open clarifications (stated as assumptions)", ""]
        out += [f"- {_cell(text)}" for text in offer.open_clarifications]
    return "\n".join(out) + "\n"


def write_technical_outputs(offer: TechnicalOffer, out_dir: str | Path) -> list[Path]:
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    json_path, md_path = folder / "technical_offer.json", folder / "technical_offer.md"
    json_path.write_text(json.dumps(technical_to_dict(offer), indent=2, ensure_ascii=False) + "\n",
                         encoding="utf-8")
    md_path.write_text(render_technical_markdown(offer), encoding="utf-8")
    return [json_path, md_path]


# ---------------------------------------------------------------- commercial offer


def build_commercial_offer(
    technical: TechnicalOffer,
    items: Sequence[PriceItem],
    terms: CommercialTerms,
) -> CommercialOffer:
    """Price the locked technical scope."""
    verify_lock(technical)
    if not items:
        raise ValueError("price list is empty")
    missing = [name for name, value in asdict(terms).items() if not str(value).strip()]
    if missing:
        raise ValueError("missing commercial terms: " + ", ".join(missing))
    return CommercialOffer(
        vendor=technical.vendor,
        scope_hash=technical.scope_hash,
        items=tuple(items),
        terms=terms,
        exclusions=tuple(
            f"{line.tag} {line.parameter}" for line in technical.lines if line.status == NOT_OFFERED
        ),
        deviations=tuple(
            f"{line.tag} {line.parameter}: required {line.required}, offered {line.offered}"
            for line in technical.lines
            if line.status == DEVIATION
        ),
        open_clarifications=technical.open_clarifications,
    )


def _money(value: Decimal) -> str:
    return f"{value.quantize(Decimal('0.01')):,}"


def render_commercial_markdown(offer: CommercialOffer) -> str:
    t = offer.terms
    out = [
        f"# Stage 3 commercial offer: {offer.vendor}",
        "",
        f"- Based on locked technical scope {offer.scope_hash[:12]}",
        "- Status: DRAFT until the vendor approves it for release",
        "",
        "| Item | Description | Qty | Unit price | Amount |",
        "|---|---|---|---|---|",
    ]
    out += [
        f"| {_cell(i.item)} | {_cell(i.description)} | {i.quantity.normalize():f} | "
        f"{_money(i.unit_price)} | {_money(i.amount)} |"
        for i in offer.items
    ]
    out += [
        f"| **Total** | | | | **{t.currency} {_money(offer.total)}** |",
        "",
        "## Terms",
        "",
        f"- Currency: {t.currency}",
        f"- Delivery terms: {t.incoterms}",
        f"- Lead time: {t.lead_time}",
        f"- Warranty: {t.warranty}",
        f"- Payment terms: {t.payment_terms}",
        f"- Offer validity: {t.validity}",
    ]
    for title, entries in (
        ("Exclusions (not offered)", offer.exclusions),
        ("Technical deviations", offer.deviations),
        ("Open clarifications (stated as assumptions)", offer.open_clarifications),
    ):
        if entries:
            out += ["", f"## {title}", ""] + [f"- {_cell(entry)}" for entry in entries]
    return "\n".join(out) + "\n"


def commercial_to_dict(offer: CommercialOffer) -> dict[str, object]:
    return {
        "stage": 3,
        "kind": "commercial_offer",
        "vendor": offer.vendor,
        "scope_hash": offer.scope_hash,
        "terms": asdict(offer.terms),
        "items": [
            {"item": i.item, "description": i.description, "quantity": str(i.quantity),
             "unit_price": str(i.unit_price), "amount": str(i.amount)}
            for i in offer.items
        ],
        "total": str(offer.total),
        "exclusions": list(offer.exclusions),
        "deviations": list(offer.deviations),
        "open_clarifications": list(offer.open_clarifications),
    }


def stage4_payload(
    technical: TechnicalOffer,
    commercial: CommercialOffer,
    requirements: Sequence[Requirement],
) -> dict[str, object]:
    """One vendor's offer in the Stage 4 input format (schema 1.0)."""
    if commercial.scope_hash != technical.scope_hash:
        raise ValueError("commercial offer does not belong to this technical offer")
    return {
        "schema_version": RFQ_SCHEMA_VERSION,
        "requirements": [asdict(req) for req in requirements],
        "vendor_data": [
            {
                "vendor": technical.vendor,
                "parameter": line.parameter,
                "value": line.offered,
                "evidence": line.evidence or "Vendor technical offer (Stage 3)",
                "claim_status": "UNVERIFIED",
            }
            for line in technical.lines
        ],
        "commercial_data": [
            {
                "vendor": commercial.vendor,
                "price": f"{commercial.total.quantize(Decimal('0.01'))}",
                "currency": commercial.terms.currency,
                "lead_time": commercial.terms.lead_time,
                "warranty": commercial.terms.warranty,
                "payment_terms": commercial.terms.payment_terms,
                "evidence": "Vendor commercial offer (Stage 3)",
                "claim_status": "UNVERIFIED",
            }
        ],
    }


def write_commercial_outputs(
    technical: TechnicalOffer,
    commercial: CommercialOffer,
    out_dir: str | Path,
) -> list[Path]:
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    requirements = [Requirement(line.tag, line.parameter, line.required) for line in technical.lines]
    paths = [folder / "commercial_offer.json", folder / "commercial_offer.md",
             folder / "stage4_offer.json"]
    paths[0].write_text(json.dumps(commercial_to_dict(commercial), indent=2, ensure_ascii=False)
                        + "\n", encoding="utf-8")
    paths[1].write_text(render_commercial_markdown(commercial), encoding="utf-8")
    paths[2].write_text(
        json.dumps(stage4_payload(technical, commercial, requirements), indent=2, ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )
    return paths


def combine_stage4_offers(payloads: Sequence[dict[str, object]]) -> dict[str, object]:
    """Merge several vendors' stage4_offer.json files into one Stage 4 input."""
    if len(payloads) < 2:
        raise ValueError("give at least two vendor offers to combine")
    requirements = payloads[0].get("requirements")
    vendor_data: list[object] = []
    commercial_data: list[object] = []
    vendors: set[str] = set()
    for index, payload in enumerate(payloads, start=1):
        if payload.get("requirements") != requirements:
            raise ValueError(f"offer {index} was made against different requirements")
        commercial = payload.get("commercial_data")
        if not isinstance(commercial, list) or len(commercial) != 1:
            raise ValueError(f"offer {index} must hold exactly one commercial entry")
        vendor = str(commercial[0].get("vendor", "")).casefold()
        if vendor in vendors:
            raise ValueError(f"vendor appears twice: {commercial[0].get('vendor')}")
        vendors.add(vendor)
        rows = payload.get("vendor_data")
        if not isinstance(rows, list):
            raise ValueError(f"offer {index} has no vendor_data list")
        vendor_data.extend(rows)
        commercial_data.extend(commercial)
    return {
        "schema_version": RFQ_SCHEMA_VERSION,
        "requirements": requirements,
        "vendor_data": vendor_data,
        "commercial_data": commercial_data,
    }
