from pattern_intelligence.service import _focused_candidates


def _candidate(pattern: str, score: float, source: str = "transparent_rule", direction: int = 1) -> dict:
    return {
        "pattern": pattern,
        "canonical_pattern": "Hammer" if "HAMMER" in pattern.upper() else pattern,
        "chart_time": 1_700_000_000,
        "source": source,
        "expected_direction": direction,
        "candidate_score": score,
        "selection_state": "qualified",
    }


def test_focused_view_collapses_synonymous_rules_but_keeps_structure() -> None:
    selected = _focused_candidates(
        [
            _candidate("Hammer", 0.79),
            _candidate("TA-Lib CDLHAMMER", 0.73, source="ta_lib"),
            _candidate("DoubleBottom", 0.76, source="price_structure"),
        ]
    )
    assert {candidate["canonical_pattern"] for candidate in selected} == {"Hammer", "DoubleBottom"}


def test_focused_view_excludes_shape_matches_without_full_context() -> None:
    provisional = _candidate("Hammer", 0.9)
    provisional["context_ready"] = False
    assert _focused_candidates([provisional]) == []
