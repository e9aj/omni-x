"""Require a complete Bandit scan as well as no medium/high findings."""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys


def evaluate_report(report: object, returncode: int) -> tuple[bool, str]:
    if not isinstance(report, dict):
        return False, "Bandit returned an invalid report"
    errors, findings, metrics = report.get("errors"), report.get("results"), report.get("metrics")
    if not isinstance(errors, list) or not isinstance(findings, list) or not isinstance(metrics, dict):
        return False, "Bandit returned an incomplete report"
    totals = metrics.get("_totals")
    if not isinstance(totals, dict) or type(totals.get("loc")) is not int or totals["loc"] < 1:
        return False, "Bandit did not report scanned source lines"
    if errors:
        return False, f"Bandit could not scan {len(errors)} source files"
    if findings:
        summaries = []
        for finding in findings:
            if not isinstance(finding, dict):
                return False, "Bandit returned an invalid finding"
            test = finding.get("test_id", "")
            line = finding.get("line_number")
            filename = str(finding.get("filename", "")).replace("\\", "/")
            if (not isinstance(test, str) or not re.fullmatch(r"B\d{3}", test)
                    or type(line) is not int or line < 1 or not re.fullmatch(r"src/[\w./-]+", filename)):
                return False, "Bandit returned an invalid finding"
            summaries.append(f"{test} {filename}:{line}")
        return False, "Bandit findings: " + ", ".join(summaries)
    if returncode != 0:
        return False, "Bandit exited unsuccessfully"
    return True, f"Bandit scanned {totals['loc']} source lines without medium/high findings"


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    try:
        result = subprocess.run([sys.executable, "-m", "bandit", "-r", "src", "-q", "--format", "json",
                                 "--severity-level", "medium"], cwd=root, capture_output=True, text=True, timeout=300)
        ok, message = evaluate_report(json.loads(result.stdout), result.returncode)
    except (OSError, ValueError, subprocess.SubprocessError):
        ok, message = False, "Bandit did not complete or return a valid report"
    print(message)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
