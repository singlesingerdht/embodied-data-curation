"""Opt-in completeness, decision priority and compatibility across quality consumers."""

from dataclasses import asdict

import pytest

from edc.algorithms.base import AlgorithmResult, Item, decide
from edc.algorithms.data_quality.adapters.results import to_result
from edc.workflows.gates import quality_gate
from edc.workflows.reviews import subject_id


def item(level):
    status = level if level in ("failed", "not_applicable") else "checked"
    return Item("window", status=status, verdict=level if status == "checked" else None,
                reason="example", remedy="repair" if level == "SALVAGE" else "")


@pytest.mark.parametrize("level,complete,expected", [
    ("PASS", False, "unassessed"),
    ("REVIEW", False, "unassessed"),
    ("not_applicable", False, "unassessed"),
    ("PASS", True, "keep"),
    ("REVIEW", True, "review"),
    ("not_applicable", None, "keep"),
    ("failed", None, "unassessed"),
    ("EXCLUDE", False, "exclude"),
    ("SALVAGE", False, "salvage"),
])
def test_decision_round_trip_and_single_pass_iterators(level, complete, expected):
    result = AlgorithmResult("fixture", [item(level)], assessment_complete=complete)
    data = result.to_dict()
    assert ("assessment_complete" in data) == (complete is not None)
    restored = AlgorithmResult.from_dict(data)
    assert restored == result
    assert decide([restored]) == decide(iter([restored])) == expected


def test_empty_iterator_is_unassessed():
    assert decide([]) == decide(iter(())) == "unassessed"


def record(name, level="PASS"):
    report = {"edc_item": asdict(item(level)), "assessment_complete": True}
    return {
        "algorithm": {"id": name}, "object": {"id": "sample", "type": "episode"},
        "status": "completed", "require_complete_assessment": True,
        "result": {"reports": [report]},
    }


def decisions(*records):
    results = (to_result(r["algorithm"]["id"], [r]) for r in records)
    return decide(results), quality_gate(records, ["sample"], "run")["sample"]["decision"]


@pytest.mark.parametrize("outer", [True, False, None])
@pytest.mark.parametrize("whole,end", [(True, 100), (False, 10), (True, 10), (False, 100)])
def test_required_scope_uses_both_record_and_native_bounds(outer, whole, end):
    row = record("scoped")
    if outer is not None:
        row["scope_complete"] = outer
    row["result"]["reports"][0]["assessment_scope"] = {
        "whole_episode": whole, "source_frame_count": 100, "original_frame_range": [0, end]
    }
    expected = "keep" if whole and end == 100 and outer is not False else "unassessed"
    assert decisions(row) == (expected, expected)


def test_legacy_records_and_undeclared_plugins_keep_their_scope_contract():
    row = record("ordinary")
    report = row["result"]["reports"][0]
    del row["require_complete_assessment"], report["assessment_complete"]
    assert decisions(row) == ("keep", "keep")
    report["assessment_scope"] = {"whole_episode": False}
    assert decisions(row) == ("keep", "keep")
    row["require_complete_assessment"] = True
    assert decisions(row) == ("unassessed", "unassessed")
    del report["assessment_scope"]
    assert decisions(row) == ("keep", "keep")
    report["assessment_complete"] = False
    assert decisions(row) == ("unassessed", "unassessed")


@pytest.mark.parametrize("level,summary,gate", [
    ("PASS", "unassessed", "unassessed"),
    ("REVIEW", "unassessed", "unassessed"),
    ("EXCLUDE", "exclude", "exclude"),
    ("SALVAGE", "salvage", "exclude"),
])
def test_partial_report_and_another_algorithm_preserve_priority(level, summary, gate):
    partial = record("partial")
    second = record("partial")["result"]["reports"][0]
    second["assessment_scope"] = {"whole_episode": False}
    partial["result"]["reports"].append(second)
    other = record("other", level)
    assert decisions(partial, other) == decisions(other, partial) == (summary, gate)


def test_missing_results_do_not_release_an_episode():
    checked = record("checked")
    missing = record("missing")
    missing.update(status="missing_input", result=None)
    assert decisions(checked, missing) == ("unassessed", "unassessed")
    gate = quality_gate([checked], ["sample"], "run", required_algorithms=["checked", "missing"])
    assert gate["sample"]["decision"] == "unassessed"


def test_resolving_a_review_cannot_supply_missing_coverage():
    row = record("review", "REVIEW")
    assert decisions(row) == ("review", "review")
    row["result"]["reports"][0]["assessment_scope"] = {"whole_episode": False}
    assert decisions(row) == ("unassessed", "unassessed")
    for action, expected in [("dismissed", "unassessed"), ("confirmed", "exclude")]:
        review = {"run_id": "run", "subject_id": subject_id(row, 0), "action": action}
        assert quality_gate([row], ["sample"], "run", reviews=[review])["sample"]["decision"] == expected
