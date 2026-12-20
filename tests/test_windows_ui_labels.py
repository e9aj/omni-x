from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_packaged_goal_start_reviews_current_checkpoint_before_dispatch():
    ui = (ROOT / "desktop/src/GoalResumeReview.tsx").read_text(encoding="utf-8")
    journey = (ROOT / "scripts/windows_ui_brain_journey.ps1").read_text(encoding="utf-8")
    for label in ("Preview start", "Start reviewed goal"):
        assert label in ui and label in journey
    assert 'I approve {starting ? "starting" : "resuming"} this exact checkpoint with these limits and policy.' in ui
    assert "I approve starting this exact checkpoint with these limits and policy." in journey
    start = journey.index("Invoke-DesktopButton 'Preview start'")
    end = journey.index("Invoke-DesktopButton 'Start reviewed goal'", start)
    review = journey[start:end]
    assert review.index("Handoff digest") < review.index("Assert-DesktopForeground")
    assert review.index("Assert-DesktopForeground") < review.index("$startApprovalPattern.Toggle()")
    assert review.index("$startApprovalPattern.Toggle()") < review.index("Assert-DesktopCheckboxState")
    assert "Invoke-DesktopButton 'Start goal'" not in journey


def test_legacy_python_comparison_is_opt_in_while_product_lpac_gates_remain():
    workflow = (ROOT / ".github/workflows/desktop.yml").read_text(encoding="utf-8")
    comparison = workflow[workflow.index("- name: Compare real LPAC workers with Python 3.11 packaging"):]
    assert "inputs.lpac_python311_comparison" in comparison.split("shell: pwsh", 1)[0]
    assert "[lpac-python311-comparison]" in comparison.split("shell: pwsh", 1)[0]
    for name in ("Validate actual packaged worker LPAC boot with synthetic input",
                 "Validate packaged Guardian LPAC worker with synthetic source",
                 "Validate actual packaged LPAC worker protocol boundaries"):
        gate = workflow[workflow.index("- name: " + name):]
        assert "always()" in gate.split("run:", 1)[0]


def test_packaged_migration_uses_the_current_accessible_input_name():
    app = (ROOT / "desktop/src/App.tsx").read_text(encoding="utf-8")
    ui = (ROOT / "desktop/src/MigrationConversationView.tsx").read_text(encoding="utf-8")
    journey = (ROOT / "scripts/windows_ui_brain_journey.ps1").read_text(encoding="utf-8")
    label = "AI conversation export path"
    assert 'lazy(() => import("./MigrationConversationView"))' in app
    assert "<MigrationConversationView" in app
    assert f'aria-label="{label}"' in ui
    assert f"'{label}'" in journey
    assert "'ChatGPT export path'" not in journey


def test_packaged_markdown_destination_requires_exact_scoped_readback():
    journey = (ROOT / "scripts/windows_ui_brain_journey.ps1").read_text(encoding="utf-8")
    semantic = journey[journey.index("function Set-VerifiedDesktopText"):journey.index("function Set-DesktopValueWithKeyboard")]
    assert "Assert-DesktopForeground" in semantic
    assert "Set-DesktopSemanticValue $name $value" in semantic
    assert "Set-DesktopValueWithKeyboard $name $value" in semantic
    assert "Set-VerifiedDesktopText 'Markdown Brain destination' $markdownDestination" in journey
    assert "$markdownConfirmation -notmatch [regex]::Escape($markdownDestination)" in journey


def test_packaged_voice_save_reviews_exact_note_before_creation():
    app = (ROOT / "desktop/src/App.tsx").read_text(encoding="utf-8")
    assert 'lazy(() => import("./VoicePanel"))' in app
    assert "<VoicePanel " in app
    ui = (ROOT / "desktop/src/VoicePanel.tsx").read_text(encoding="utf-8")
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


def test_packaged_guardian_requires_preview_and_acknowledged_closure():
    ui = (ROOT / "desktop/src/SecurityView.tsx").read_text(encoding="utf-8")
    journey = (ROOT / "scripts/windows_ui_brain_journey.ps1").read_text(encoding="utf-8")
    for label in ("Preview report metadata without saving", "Import this reviewed report",
                  "Review assessment closure", "Close this reviewed record"):
        assert label in ui and label in journey
    assert "'Import unverified findings'" not in journey
    assert "'Close assessment record'" not in journey
    assert journey.index("Invoke-DesktopButton 'Preview report metadata without saving'") < journey.index(
        "Invoke-DesktopButton 'Import this reviewed report'")
    assert "Guardian report preview saved findings before approval" in journey
    assert "Assert-DesktopCheckboxState $label" in journey

def test_workspace_profile_notice_has_an_accessible_name():
    ui = (ROOT / "desktop/src/App.tsx").read_text(encoding="utf-8")
    workspace = (ROOT / "desktop/src/AppearanceWorkspace.tsx").read_text(encoding="utf-8")
    journey = (ROOT / "scripts/windows_ui_brain_journey.ps1").read_text(encoding="utf-8")
    assert 'lazy(() => import("./AppearanceWorkspace"))' in ui
    assert '<AppearanceWorkspace' in ui
    assert '<p role="status" aria-label={workspaceProfileNotice}>{workspaceProfileNotice}</p>' in workspace
    assert "Find-DesktopTextContaining -fragment $appliedNotice" in journey
    assert 'No agent or workflow was executed.' in ui


def test_profile_dialog_requires_exact_native_owner_and_foreground():
    journey = (ROOT / "scripts/windows_ui_brain_journey.ps1").read_text(encoding="utf-8")
    profile = (ROOT / "scripts/windows_profile_export_journey.ps1").read_text(encoding="utf-8")
    native = journey[journey.index("public static IntPtr FindOwnedDialog"):journey.index("private struct GuiThreadInfo")]
    assert "pid != ownerPid" in native
    assert "GetWindow(candidate, 4)" in native
    assert "current == owner || GetAncestor(current, 2) == owner" in native
    assert "StringComparison.Ordinal" in native
    assert "duplicate" in native
    assert "FindOwnedDialog($WindowHandle" in profile
    assert "GetForegroundWindow() -ne $dialogHandle" in profile
    assert "Invoke-ExactFocusedDesktopButton $controlName" in profile
    assert "Set-VerifiedDesktopText 'Objective' $goalObjective" in journey
    assert "Set-VerifiedDesktopText 'Acceptance criteria · one per line' $goalCriteria" in journey


def test_file_picker_uses_owned_dialog_and_scoped_writable_filename():
    journey = (ROOT / "scripts/windows_ui_brain_journey.ps1").read_text(encoding="utf-8")
    helper = (ROOT / "scripts/windows_profile_export_diagnostic.ps1").read_text(encoding="utf-8")
    profile = (ROOT / "scripts/windows_profile_export_journey.ps1").read_text(encoding="utf-8")
    upload = journey[journey.index("function Upload-DesktopFile"):journey.index("if (-not $ChatGPTOnly)", journey.index("function Upload-DesktopFile"))]
    assert "FindOwnedDialog($WindowHandle, $title)" in upload
    assert "Set-OmnixOwnedDialogFilename $WindowHandle $dialogHandle $dialogTitle $fullPath" in upload
    assert "SendUnicodeText" not in upload and "RootElement" not in upload
    assert "Set-OmnixOwnedDialogFilename $WindowHandle $dialogHandle" in profile
    assert "'1152'" in helper and "'1148'" in helper
    assert "$candidates.Count -ne 1" in helper and "$value.Current.IsReadOnly" in helper
    assert "FindOwnedDialog($owner, $title) -ne $handle" in helper
    assert "$value.Current.Value -cne $path" in helper


def test_responsive_region_diagnostics_preserve_geometry_requirements():
    workflow = (ROOT / ".github/workflows/desktop.yml").read_text(encoding="utf-8")
    start = workflow.index("$regions = @()")
    end = workflow.index("$bitmap = [System.Drawing.Bitmap]::new", start)
    checks = workflow[start:end]
    assert "Name = 'Conversation'; Minimum = 0.15" in checks
    assert "Name = 'Mission Control'; Minimum = 0.45" in checks
    assert '$rect.Width -le 0 -or $rect.Height -le 0' in checks
    assert 'Test-OmnixLayoutRegionPosition $uiaBounds.Left $uiaBounds.Width $rect.Left $column.Minimum' in checks
    assert '$uiaBounds = $root.Current.BoundingRectangle' in workflow[:start]
    assert 'if ($uiaBounds.Width -le 0 -or $uiaBounds.Height -le 0)' in workflow[:start]
    geometry = (ROOT / 'scripts/windows_layout_geometry.ps1').read_text(encoding='utf-8')
    assert '$RegionLeft -ge ($RootLeft + ($RootWidth * $Minimum))' in geometry
    assert './scripts/test_windows_layout_geometry.ps1' in workflow
    assert '$regions[1].Rect.Width -lt 380' in checks
    assert 'throw "Responsive layout region unavailable' in checks
    assert 'Responsive region evidence:' in checks

def test_filename_failure_evidence_is_bounded_and_does_not_report_values():
    helper = (ROOT / "scripts/windows_profile_export_diagnostic.ps1").read_text(encoding="utf-8")
    evidence = helper[helper.index("function Get-OmnixDialogFilenameEvidence"):helper.index("function Get-OmnixDialogFilenameControl")]
    assert "host-type=$hostType" in evidence and "host-writable=$hostWritableEdits" in evidence
    assert "[Math]::Min(99, $children.Count)" in evidence
    assert "$filenameHost.GetCurrentPattern" in evidence
    assert ".Current.Value" not in evidence and ".Current.Name" not in evidence
    assert "$host =" not in evidence
