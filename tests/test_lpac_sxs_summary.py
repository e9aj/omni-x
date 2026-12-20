"""The hosted side-by-side diagnostic never prints private trace content."""
from pathlib import Path

import pytest

from scripts.summarise_lpac_sxs import MAX_TRACE_BYTES, summarise_trace


def test_side_by_side_summary_keeps_only_fixed_categories_and_codes(tmp_path: Path):
    trace = tmp_path / "private-sxs.txt"
    trace.write_text(
        "INFO: Starting private C:\\Users\\owner\\token\\python313.dll\n"
        "ERROR: Cannot resolve reference private-secret-assembly, Error = 0x80070005\n"
        "ERROR: Access is denied for private-path, Error = 0x00000005\n"
        "ERROR: Invalid manifest at private-path\n",
        encoding="utf-16",
    )
    summary = summarise_trace(trace)
    assert summary == {
        "error_categories": {"access_denied": 1, "assembly_resolution": 1, "manifest_parse": 1,
                             "other_error": 0},
        "stage_counts": {"generation_started": 0, "manifest_examined": 0,
                         "assembly_resolution": 0, "generation_finished": 0},
        "error_codes": ["0x00000005", "0x80070005"],
        "line_count": 4, "truncated": False,
    }
    assert "private" not in str(summary) and "token" not in str(summary)


def test_side_by_side_stage_counts_do_not_expose_manifest_or_assembly_names(tmp_path: Path):
    trace = tmp_path / "trace.txt"
    trace.write_text("INFO: Begin activation context generation private\n"
                     "INFO: Parsing manifest private\nINFO: Resolving assembly private\n"
                     "INFO: End activation context generation private\n", encoding="utf-8")
    summary = summarise_trace(trace)
    assert summary["stage_counts"] == {"generation_started": 1, "manifest_examined": 1,
                                       "assembly_resolution": 1, "generation_finished": 1}
    assert "private" not in str(summary)


def test_side_by_side_summary_rejects_oversized_trace(tmp_path: Path):
    trace = tmp_path / "oversized.txt"
    trace.write_bytes(b"x" * (MAX_TRACE_BYTES + 1))
    with pytest.raises(ValueError, match="size limit"):
        summarise_trace(trace)
