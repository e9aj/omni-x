from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_packaged_migration_uses_the_current_accessible_input_name():
    ui = (ROOT / "desktop/src/App.tsx").read_text(encoding="utf-8")
    journey = (ROOT / "scripts/windows_ui_brain_journey.ps1").read_text(encoding="utf-8")
    label = "AI conversation export path"
    assert f'aria-label="{label}"' in ui
    assert f"'{label}'" in journey
    assert "'ChatGPT export path'" not in journey
