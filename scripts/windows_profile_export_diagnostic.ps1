function Get-OmnixProfileExportNoticeCategory {
  param([string[]]$Names, [string]$ExpectedName)
  if ([string]::IsNullOrWhiteSpace($ExpectedName) -or $ExpectedName.Length -gt 50 -or
      $ExpectedName -match '[\x00-\x1f\x7f]' -or $Names.Count -gt 10000) { return 'unavailable' }
  # Match complete accessible status names. The page also contains the word
  # "Exported" in its static explanation, which proves no action occurred.
  $success = 'Exported “{0}” without provider, account, path or team identifiers.' -f $ExpectedName
  if ($Names -ccontains $success) { return 'completed_without_dialog' }
  if ($Names -ccontains 'Profile export cancelled. No file was created.') { return 'cancelled' }
  if ($Names -ccontains 'Profile export could not be confirmed. Check the destination before retrying. Choose a new .json file in a local folder without redirects.') { return 'export_error' }
  if ($Names -ccontains 'Profile export could not be confirmed. Check the selected destination.') { return 'export_error' }
  if ($Names -ccontains 'Opening the local profile save dialog…') { return 'opening' }
  return 'completion_not_observed'
}

function Get-OmnixDialogFilenameControl($dialog) {
  # Explorer-style common dialogs document edt1 (1152) and cmb13 (1148).
  # Some UI Automation providers expose the label on the combo, not its edit.
  $scope = [System.Windows.Automation.TreeScope]::Descendants
  $idProperty = [System.Windows.Automation.AutomationElement]::AutomationIdProperty
  $typeProperty = [System.Windows.Automation.AutomationElement]::ControlTypeProperty
  $nameProperty = [System.Windows.Automation.AutomationElement]::NameProperty
  $editType = [System.Windows.Automation.ControlType]::Edit
  $comboType = [System.Windows.Automation.ControlType]::ComboBox
  function Get-WritableFilenameValue($element, $allowedType) {
    try {
      $current = $element.Current
      if (-not $current.IsEnabled -or $current.IsOffscreen -or $current.IsPassword -or $current.ControlType -ne $allowedType) { return $false }
      $value = $element.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
      return $null -ne $value -and $value.Current.IsReadOnly -eq $false
    } catch { return $false }
  }
  # Modern Common Item Dialogs may expose ValuePattern on the editable
  # ComboBox itself, with no accessible Edit child. Resolve the filename combo
  # before considering its children so the same field is never counted twice.
  $combos = @{}
  $comboById = [System.Windows.Automation.AndCondition]::new(
    [System.Windows.Automation.PropertyCondition]::new($idProperty, '1148'),
    [System.Windows.Automation.PropertyCondition]::new($typeProperty, $comboType))
  $comboByName = [System.Windows.Automation.AndCondition]::new(
    [System.Windows.Automation.PropertyCondition]::new($nameProperty, 'File name:'),
    [System.Windows.Automation.PropertyCondition]::new($typeProperty, $comboType))
  foreach ($condition in @($comboById, $comboByName)) {
    foreach ($combo in $dialog.FindAll($scope, $condition)) {
      try {
        $key = $combo.GetRuntimeId() -join ','
        if ($key) { $combos[$key] = $combo }
      } catch { }
    }
  }
  if ($combos.Count -gt 1) { throw 'The owned dialog filename control is ambiguous' }
  $editCondition = [System.Windows.Automation.PropertyCondition]::new($typeProperty, $editType)
  $candidates = @{}
  function Add-FilenameEdit($element) {
    if (-not (Get-WritableFilenameValue $element $editType)) { return }
    try {
      $key = $element.GetRuntimeId() -join ','
      if ($key) { $candidates[$key] = $element }
    } catch { }
  }
  if ($combos.Count -eq 1) {
    $combo = @($combos.Values)[0]
    if (Get-WritableFilenameValue $combo $comboType) { return $combo }
    foreach ($edit in $combo.FindAll($scope, $editCondition)) { Add-FilenameEdit $edit }
  } else {
    $direct = [System.Windows.Automation.AndCondition]::new(
      [System.Windows.Automation.PropertyCondition]::new($idProperty, '1152'), $editCondition)
    $named = [System.Windows.Automation.AndCondition]::new(
      [System.Windows.Automation.PropertyCondition]::new($nameProperty, 'File name:'), $editCondition)
    foreach ($condition in @($direct, $named)) {
      foreach ($edit in $dialog.FindAll($scope, $condition)) { Add-FilenameEdit $edit }
    }
  }
  if ($candidates.Count -ne 1) { throw 'The owned dialog filename control is unavailable or ambiguous' }
  return @($candidates.Values)[0]
}

function Set-OmnixOwnedDialogFilename([IntPtr]$owner, [IntPtr]$handle, [string]$title, [string]$path) {
  if ($handle -eq [IntPtr]::Zero -or [OmnixUiNativeWindow]::FindOwnedDialog($owner, $title) -ne $handle -or
      [OmnixUiNativeWindow]::GetForegroundWindow() -ne $handle) { throw 'The owned file dialog does not have foreground' }
  $dialog = [System.Windows.Automation.AutomationElement]::FromHandle($handle)
  if (-not $dialog -or [IntPtr]::new([int]$dialog.Current.NativeWindowHandle) -ne $handle) { throw 'The owned file dialog is unavailable' }
  $edit = Get-OmnixDialogFilenameControl $dialog
  $value = $edit.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
  if ([OmnixUiNativeWindow]::FindOwnedDialog($owner, $title) -ne $handle -or
      [OmnixUiNativeWindow]::GetForegroundWindow() -ne $handle) { throw 'The owned file dialog changed' }
  $value.SetValue($path)
  if ($value.Current.Value -cne $path -or [OmnixUiNativeWindow]::FindOwnedDialog($owner, $title) -ne $handle -or
      [OmnixUiNativeWindow]::GetForegroundWindow() -ne $handle) {
    throw 'The owned file dialog filename or foreground changed'
  }
}
