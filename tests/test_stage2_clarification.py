"""Tests for Stage 2: RFQ -> vendor clarification list."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from industrial_rfq.cli import main
from industrial_rfq.stage1_rfq.product_categories import (
    get_product_category,
    list_product_categories,
)
from industrial_rfq.stage2_clarification.checklist import PARAMETER_ALIASES
from industrial_rfq.stage2_clarification.clarify import (
    AI_SUGGESTION,
    MISSING,
    UNCLEAR,
    ai_ambiguities,
    approve_items,
    build_clarification_report,
    render_email,
    report_from_dict,
    report_to_dict,
)

RFQ = """RFQ for cement mill main drive motor
Rated power: 2500 kW
Voltage: 6.6 kV, 50 Hz
Speed: 990 rpm
Enclosure: IP55
Efficiency class IE3
Mounting: TBD
Applicable standards: IEC 60034
Delivery: CIF Chittagong
Payment: TBD
Warranty: 18 months from commissioning
Painting as per site requirement
"""


def _by_topic(report, fragment):
    return [item for item in report.items if fragment.lower() in item.topic.lower()]


def test_every_category_parameter_has_aliases():
    for category in list_product_categories():
        for parameter in category.parameters:
            assert parameter.key in PARAMETER_ALIASES, (category.key, parameter.key)


def test_dcs_category_exists():
    dcs = get_product_category("DCS")
    assert dcs is not None
    assert any(p.key == "io_count" and p.mandatory for p in dcs.parameters)


def test_report_flags_missing_unclear_and_covered():
    report = build_clarification_report(RFQ, category="MOTOR", rfq_source="rfq.txt")
    covered = {topic.topic for topic in report.covered}
    assert any("Rated power" in t for t in covered)
    wording = [item for item in report.items if item.source == "wording"]
    assert any(item.rfq_line == "Mounting: TBD" and item.status == UNCLEAR for item in wording)
    schedule = _by_topic(report, "schedule")
    assert schedule and schedule[0].status == MISSING
    payment = _by_topic(report, "Payment")
    assert payment and payment[0].status == UNCLEAR and payment[0].blocking
    assert payment[0].rfq_line == "Payment: TBD"
    damages = _by_topic(report, "Liquidated")
    assert damages and damages[0].status == MISSING and damages[0].blocking
    assert not _by_topic(report, "Warranty")
    assert all(not item.approved for item in report.items)
    assert [item.id for item in report.items][:2] == ["C01", "C02"]
    blocking_flags = [item.blocking for item in report.items]
    assert blocking_flags == sorted(blocking_flags, reverse=True)


def test_unknown_category_and_empty_text_raise():
    with pytest.raises(ValueError):
        build_clarification_report(RFQ, category="NOPE")
    with pytest.raises(ValueError):
        build_clarification_report("   \n", category="MOTOR")


def test_no_category_uses_project_checklist_only():
    report = build_clarification_report(RFQ)
    assert report.category is None
    assert report.notes
    assert all(item.source != "category" for item in report.items)


def test_ai_items_kept_only_with_real_rfq_line():
    ai_items = [
        {"topic": "Painting", "question": "Which paint system?", "why": "x",
         "rfq_line": "Painting as per site requirement"},
        {"topic": "Invented", "question": "Q?", "rfq_line": "This line is not in the RFQ"},
        {"topic": "No question", "rfq_line": "Speed: 990 rpm"},
    ]
    report = build_clarification_report(RFQ, category="MOTOR", ai_items=ai_items)
    ai = [item for item in report.items if item.status == AI_SUGGESTION]
    assert len(ai) == 1 and ai[0].topic == "Painting" and not ai[0].blocking


def test_ai_ambiguities_parses_json_and_ignores_garbage():
    reply = 'Sure: [{"topic": "A", "question": "B?", "rfq_line": "Speed: 990 rpm"}, 5]'
    assert ai_ambiguities(lambda prompt: reply, RFQ) == [
        {"topic": "A", "question": "B?", "rfq_line": "Speed: 990 rpm"}
    ]
    assert ai_ambiguities(lambda prompt: "no json here", RFQ) == []
    assert ai_ambiguities(lambda prompt: "[not json", RFQ) == []


def test_approval_round_trip_and_email():
    report = build_clarification_report(RFQ, category="MOTOR", rfq_source="rfq.txt")
    with pytest.raises(ValueError):
        render_email(report)
    with pytest.raises(ValueError):
        approve_items(report, ["C99"])
    restored = report_from_dict(json.loads(json.dumps(report_to_dict(report))))
    approved = approve_items(restored, ["c01", "C02"])
    assert [i.id for i in approved.items if i.approved] == ["C01", "C02"]
    email = render_email(approved)
    assert "1." in email and "2." in email and "3." not in email
    assert all(i.approved for i in approve_items(restored, ["all"]).items)


def test_cli_clarify_and_approve(tmp_path: Path, capsys):
    rfq = tmp_path / "rfq.txt"
    rfq.write_text(RFQ, encoding="utf-8")
    out = tmp_path / "out"
    assert main(["clarify", str(rfq), "--category", "motor", "--out-dir", str(out)]) == 0
    assert (out / "clarifications.json").is_file()
    assert (out / "clarifications.md").is_file()
    assert not (out / "clarification-email.txt").exists()
    assert main(["clarify-approve", str(out / "clarifications.json"), "--approve", "C01"]) == 0
    assert (out / "clarification-email.txt").is_file()
    assert main(["clarify-approve", str(out / "clarifications.json"), "--approve", "C99"]) == 2
    assert main(["clarify", str(tmp_path / "missing.txt"), "--out-dir", str(out)]) == 2
    assert main(["clarify", str(rfq), "--category", "NOPE", "--out-dir", str(out)]) == 2
    capsys.readouterr()
