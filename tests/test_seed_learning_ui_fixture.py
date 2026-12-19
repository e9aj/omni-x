"""Keep the packaged learning seed aligned with the governed Store contract."""

import json

from scripts.seed_learning_ui_fixture import main


def test_packaged_learning_fixture_reaches_applied_rollback_state(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("OMNIX_DATA_DIR", str(tmp_path))

    assert main() == 0
    fixture = json.loads(capsys.readouterr().out)
    assert fixture["improvement_proposal_id"]
    assert fixture["rollback_proposal_id"]
    assert fixture["rollback_source_revision"] != fixture["rollback_applied_revision"]
