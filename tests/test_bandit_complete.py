import pytest

from scripts.check_bandit_complete import evaluate_report


def report(**changes):
    return {"errors": [], "results": [], "metrics": {"_totals": {"loc": 10}}, **changes}


def test_complete_scan_requires_success_and_source_lines():
    assert evaluate_report(report(), 0)[0]
    assert not evaluate_report(report(), 1)[0]
    assert not evaluate_report(report(metrics={"_totals": {"loc": 0}}), 0)[0]
    assert not evaluate_report(report(errors=[{"reason": "scan failed"}]), 0)[0]


def test_findings_and_malformed_reports_fail_closed():
    finding = {"test_id": "B608", "filename": "src/omnix/example.py", "line_number": 12}
    ok, message = evaluate_report(report(results=[finding]), 0)
    assert not ok and "B608 src/omnix/example.py:12" in message
    for invalid in (None, {}, report(errors=None), report(results=[{}]),
                    report(results=[finding | {"filename": "outside\npath"}])):
        assert not evaluate_report(invalid, 0)[0]
