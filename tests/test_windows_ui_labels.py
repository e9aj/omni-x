from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_packaged_migration_uses_the_current_accessible_input_name():
    ui = (ROOT / "desktop/src/App.tsx").read_text(encoding="utf-8")
    journey = (ROOT / "scripts/windows_ui_brain_journey.ps1").read_text(encoding="utf-8")
    label = "AI conversation export path"
    assert f'aria-label="{label}"' in ui
    assert f"'{label}'" in journey
    assert "'ChatGPT export path'" not in journey


def test_packaged_voice_save_reviews_exact_note_before_creation():
    ui = (ROOT / "desktop/src/App.tsx").read_text(encoding="utf-8")
    journey = (ROOT / "scripts/windows_ui_brain_journey.ps1").read_text(encoding="utf-8")
    for label in ("Preview exact local note", "Exact meeting record note review",
                  "Create reviewed Brain note", "Open verified meeting note"):
        assert label in ui and label in journey
    start = journey.index("Invoke-DesktopButton 'Preview exact local note'")
    end = journey.index("Packaged Voice journey passed", start)
    voice = journey[start:end]
    assert voice.index("Exact meeting record note review") < voice.index("Invoke-DesktopButton 'Create reviewed Brain note'")
    assert "$meetingNoteValue -cne $expectedMeetingNote" in voice
    assert "$meetingNoteApi.content -cne $expectedMeetingNote" in voice
    assert "'Save transcript to Brain'" not in voice
