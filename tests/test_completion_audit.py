from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "docs/COMPLETION_AUDIT.md"
STATES = {
    "Implemented and verified", "Implemented but unverified", "Partially implemented",
    "Not implemented", "Blocked", "Explicitly deferred",
}


def test_completion_audit_covers_master_and_product_requirements():
    master = (ROOT / "MASTER_ROADMAP.md").read_text(encoding="utf-8")
    audit = AUDIT.read_text(encoding="utf-8")
    master_ids = set(re.findall(r"^\| (P\d-\d{2}) \|", master, re.MULTILINE))
    rows = re.findall(r"^\| ((?:P\d|PRODUCT|INTEL)-\d{2})(?: [^|]+)? \| ([^|]+) \| ([^|]+) \|$",
                      audit, re.MULTILINE)
    ids = [ident for ident, _, _ in rows]
    assert len(ids) == len(set(ids))
    expected = master_ids | {f"PRODUCT-{i:02}" for i in range(1, 21)} | {f"INTEL-{i:02}" for i in range(1, 6)}
    assert master_ids and set(ids) == expected
    for _, state, evidence in rows:
        assert state in STATES
        links = re.findall(r"\]\((\.\./[^)]+)\)", evidence)
        assert links
        for link in links:
            target = (AUDIT.parent / link).resolve()
            assert target.is_relative_to(ROOT) and target.is_file(), link
