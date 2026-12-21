"""Tests for Stage 3: technical offer, technical lock, commercial offer."""

from __future__ import annotations

import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from industrial_rfq.cli import main
from industrial_rfq.shared.industrial import Requirement, build_report, load_rfq_input
from industrial_rfq.stage3_offer.offer import (
    BASIS_DECLARED_UNCONFIRMED,
    BASIS_MATCHED,
    COMPLIES,
    DEVIATION,
    NEEDS_INPUT,
    NOT_OFFERED,
    CommercialTerms,
    DatasheetRow,
    PriceItem,
    build_commercial_offer,
    build_technical_offer,
    combine_stage4_offers,
    lock_technical_offer,
    scope_hash,
    stage4_payload,
    technical_from_dict,
    technical_to_dict,
)

REQUIREMENTS = [
    Requirement("R-01", "Rated voltage", "6.6 kV"),
    Requirement("R-02", "Motor power", ">= 2500 kW"),
    Requirement("R-03", "Efficiency class", "IE3"),
    Requirement("R-04", "Ingress protection", "IP55"),
    Requirement("R-05", "Space heater", "Required"),
]

TERMS = CommercialTerms("USD", "CIF Chattogram", "16 weeks", "18 months",
                        "30% advance, 70% against shipping documents", "90 days")


def _datasheet() -> list[DatasheetRow]:
    return [
        DatasheetRow("Rated voltage", "6600 V", evidence="Datasheet p.1"),
        DatasheetRow("Motor power", "2800 kW", evidence="Datasheet p.1"),
        DatasheetRow("Efficiency class", "IE2", remark="IE3 frame not available at 2800 kW"),
        DatasheetRow("Ingress protection", "IP55"),
        DatasheetRow("Space heater", "", compliance=NOT_OFFERED),
    ]


def _locked():
    offer = build_technical_offer("Vendor A", REQUIREMENTS, _datasheet())
    return lock_technical_offer(offer, "Engineer X")


def test_statuses_follow_the_datasheet() -> None:
    offer = build_technical_offer("Vendor A", REQUIREMENTS, _datasheet())
    status = {line.tag: line.status for line in offer.lines}
    assert status == {"R-01": COMPLIES, "R-02": COMPLIES, "R-03": DEVIATION,
                      "R-04": COMPLIES, "R-05": NOT_OFFERED}
    assert offer.lines[0].basis == BASIS_MATCHED


def test_missing_value_is_never_complies() -> None:
    offer = build_technical_offer("Vendor A", REQUIREMENTS, _datasheet()[:2])
    assert [line.status for line in offer.lines[2:]] == [NEEDS_INPUT] * 3


def test_vendor_declared_complies_is_flagged_when_values_differ() -> None:
    rows = [DatasheetRow("Efficiency class", "IE2", compliance=COMPLIES)]
    line = build_technical_offer("Vendor A", REQUIREMENTS[2:3], rows).lines[0]
    assert line.status == COMPLIES and line.basis == BASIS_DECLARED_UNCONFIRMED


def test_tag_binding_and_extra_items() -> None:
    rows = [DatasheetRow("", "IP66", tag="R-04"), DatasheetRow("Bearing", "Roller")]
    offer = build_technical_offer("Vendor A", REQUIREMENTS[3:4], rows)
    assert offer.lines[0].offered == "IP66" and offer.lines[0].status == DEVIATION
    assert [row.parameter for row in offer.extra_items] == ["Bearing"]


def test_lock_refuses_open_lines_and_needs_a_name() -> None:
    offer = build_technical_offer("Vendor A", REQUIREMENTS, _datasheet()[:2])
    with pytest.raises(ValueError, match="still need input"):
        lock_technical_offer(offer, "Engineer X")
    with pytest.raises(ValueError, match="--by"):
        lock_technical_offer(build_technical_offer("Vendor A", REQUIREMENTS, _datasheet()), " ")


def test_commercial_refuses_unlocked_or_changed_scope() -> None:
    items = [PriceItem("Motor", "", Decimal("1"), Decimal("1000"))]
    draft = build_technical_offer("Vendor A", REQUIREMENTS, _datasheet())
    with pytest.raises(ValueError, match="not locked"):
        build_commercial_offer(draft, items, TERMS)
    locked = _locked()
    tampered = replace(locked, lines=(replace(locked.lines[2], status=COMPLIES),) + locked.lines[3:])
    with pytest.raises(ValueError, match="fingerprint"):
        build_commercial_offer(tampered, items, TERMS)


def test_commercial_offer_totals_and_lists_exclusions() -> None:
    items = [PriceItem("Motor", "2800 kW", Decimal("2"), Decimal("150000")),
             PriceItem("Spares", "", Decimal("1"), Decimal("5000.50"))]
    offer = build_commercial_offer(_locked(), items, TERMS)
    assert offer.total == Decimal("305000.50")
    assert offer.exclusions == ("R-05 Space heater",)
    assert len(offer.deviations) == 1 and "IE2" in offer.deviations[0]
    with pytest.raises(ValueError, match="missing commercial terms"):
        build_commercial_offer(_locked(), items, replace(TERMS, validity=""))


def test_json_round_trip_keeps_the_hash() -> None:
    locked = _locked()
    again = technical_from_dict(json.loads(json.dumps(technical_to_dict(locked))))
    assert scope_hash(again) == locked.scope_hash


def test_stage4_payload_loads_in_stage4(tmp_path: Path) -> None:
    locked = _locked()
    a = stage4_payload(locked, build_commercial_offer(
        locked, [PriceItem("Motor", "", Decimal("1"), Decimal("300000"))], TERMS), REQUIREMENTS)
    other = lock_technical_offer(
        build_technical_offer("Vendor B", REQUIREMENTS, _datasheet()), "Engineer Y")
    b = stage4_payload(other, build_commercial_offer(
        other, [PriceItem("Motor", "", Decimal("1"), Decimal("280000"))], TERMS), REQUIREMENTS)
    path = tmp_path / "stage4.json"
    path.write_text(json.dumps(combine_stage4_offers([a, b])), encoding="utf-8")
    requirements, vendor_data, commercial = load_rfq_input(path)
    assert len(requirements) == 5 and len(commercial) == 2
    report = build_report(requirements, vendor_data, commercial)
    assert report
    with pytest.raises(ValueError, match="twice"):
        combine_stage4_offers([a, a])


def test_cli_end_to_end(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    req = tmp_path / "req.csv"
    req.write_text("tag,parameter,required\nR-01,Rated voltage,415 V\nR-02,Motor power,75 kW\n",
                   encoding="utf-8")
    sheet = tmp_path / "sheet.csv"
    sheet.write_text("parameter,value,evidence\nRated voltage,415 V,p1\nMotor power,75 kW,p1\n",
                     encoding="utf-8")
    prices = tmp_path / "prices.csv"
    prices.write_text("item,quantity,unit_price\nMotor 75 kW,2,\"4,500\"\n", encoding="utf-8")
    out = tmp_path / "offer"
    assert main(["offer-draft", str(req), "--datasheet", str(sheet), "--vendor", "Vendor A",
                 "--out-dir", str(out)]) == 0
    tech = out / "technical_offer.json"
    common = ["--prices", str(prices), "--currency", "usd", "--incoterms", "FOB",
              "--lead-time", "8 weeks", "--warranty", "12 months", "--payment", "LC",
              "--validity", "60 days"]
    assert main(["offer-commercial", str(tech), *common]) == 2
    assert "not locked" in capsys.readouterr().err
    assert main(["offer-lock", str(tech), "--by", "Engineer X"]) == 0
    assert main(["offer-commercial", str(tech), *common]) == 0
    stage4 = json.loads((out / "stage4_offer.json").read_text(encoding="utf-8"))
    assert stage4["commercial_data"][0]["price"] == "9000.00"
    assert stage4["commercial_data"][0]["currency"] == "USD"
    assert "LOCKED" in (out / "technical_offer.md").read_text(encoding="utf-8")


def test_yaml_datasheet(tmp_path: Path) -> None:
    pytest.importorskip("yaml")
    from industrial_rfq.stage3_offer.offer import load_datasheet

    sheet = tmp_path / "sheet.yaml"
    sheet.write_text("- parameter: Rated voltage\n  value: 415 V\n- tag: R-02\n  compliance: not offered\n",
                     encoding="utf-8")
    rows = load_datasheet(sheet)
    assert rows[0].value == "415 V" and rows[1].compliance == NOT_OFFERED
