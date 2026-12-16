from industrial_rfq.stage4_evaluation.integrated_evaluation import build_integrated_evaluation


def _technical(vendor: str, score: float, **extra: int | float) -> dict[str, object]:
    return {
        "vendor": vendor,
        "technical_score": score,
        "evidence_coverage_pct": 100.0,
        "conflict_count": 0,
        "major_deviation_count": 0,
        "missing_evidence_count": 0,
        **extra,
    }


def _commercial(vendor: str, price: float | None, currency: str = "USD") -> dict[str, object]:
    return {
        "vendor": vendor,
        "price": price,
        "currency": currency,
        "lead_time_weeks": 10,
        "warranty_months": 24,
        "payment_terms": "30% advance",
        "flags": [],
    }


def _by_vendor(result: dict[str, object]) -> dict[str, dict[str, object]]:
    profiles = result["vendor_profiles"]
    assert isinstance(profiles, list)
    return {p["vendor"]: p for p in profiles}


def test_weighted_rank_follows_integrated_score_and_l_labels_follow_price() -> None:
    result = build_integrated_evaluation(
        [_technical("A", 95), _technical("B", 70), _technical("C", 85)],
        [_commercial("A", 120_000), _commercial("B", 100_000), _commercial("C", 110_000)],
    )
    rows = _by_vendor(result)  # type: ignore[arg-type]
    assert [p["vendor"] for p in result["vendor_profiles"]] == ["A", "C", "B"]
    assert (rows["A"]["weighted_rank"], rows["C"]["weighted_rank"], rows["B"]["weighted_rank"]) == (1, 2, 3)
    assert (rows["B"]["price_rank"], rows["C"]["price_rank"], rows["A"]["price_rank"]) == ("L1", "L2", "L3")
    assert "decision support" in str(result["formula"]["ranking_note"])


def test_every_vendor_gets_l_label_even_when_technical_gate_blocks() -> None:
    result = build_integrated_evaluation(
        [_technical("A", 90), _technical("B", 60, major_deviation_count=1)],
        [_commercial("A", 200), _commercial("B", 100)],
    )
    rows = _by_vendor(result)  # type: ignore[arg-type]
    assert rows["B"]["technical_gate"] == "BLOCKED"
    assert rows["B"]["price_rank"] == "L1"
    assert rows["A"]["price_rank"] == "L2"


def test_equal_prices_and_scores_share_labels() -> None:
    result = build_integrated_evaluation(
        [_technical("A", 80), _technical("B", 80), _technical("C", 70)],
        [_commercial("A", 100), _commercial("B", 100), _commercial("C", 150)],
    )
    rows = _by_vendor(result)  # type: ignore[arg-type]
    assert rows["A"]["price_rank"] == rows["B"]["price_rank"] == "L1"
    assert rows["C"]["price_rank"] == "L3"
    assert rows["A"]["weighted_rank"] == rows["B"]["weighted_rank"] == 1
    assert rows["C"]["weighted_rank"] == 3


def test_missing_price_gets_no_label_with_reason() -> None:
    result = build_integrated_evaluation(
        [_technical("A", 80), _technical("B", 80)],
        [_commercial("A", 100), _commercial("B", None)],
    )
    rows = _by_vendor(result)  # type: ignore[arg-type]
    assert rows["A"]["price_rank"] == "L1"
    assert rows["B"]["price_rank"] is None
    assert "missing" in str(rows["B"]["price_rank_note"])


def test_mixed_currencies_get_no_labels() -> None:
    result = build_integrated_evaluation(
        [_technical("A", 80), _technical("B", 80)],
        [_commercial("A", 100, "USD"), _commercial("B", 90, "EUR")],
    )
    for row in result["vendor_profiles"]:
        assert row["price_rank"] is None
        assert "one currency" in row["price_rank_note"]
