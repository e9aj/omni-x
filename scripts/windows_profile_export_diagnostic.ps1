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

function Get-OmnixDialogFilenameEvidence($dialog) {
  # Counts only. UIA names, values, paths and window titles may contain user data.
  $scope = [System.Windows.Automation.TreeScope]::Descendants
  $id = [System.Windows.Automation.AutomationElement]::AutomationIdProperty
  $type = [System.Windows.Automation.AutomationElement]::ControlTypeProperty
  $name = [System.Windows.Automation.AutomationElement]::NameProperty
  $edit = [System.Windows.Automation.ControlType]::Edit
  function Count-Matches($condition) {
    try { return [Math]::Min(99, $dialog.FindAll($scope, $condition).Count) } catch { return -1 }
  }
  $hostCount = Count-Matches ([System.Windows.Automation.PropertyCondition]::new($id, 'FileNameControlHost'))
  $legacyCombo = Count-Matches ([System.Windows.Automation.PropertyCondition]::new($id, '1148'))
  $legacyEdit = Count-Matches ([System.Windows.Automation.PropertyCondition]::new($id, '1152'))
  $labelled = Count-Matches ([System.Windows.Automation.AndCondition]::new(
    [System.Windows.Automation.PropertyCondition]::new($name, 'File name:'),
    [System.Windows.Automation.PropertyCondition]::new($type, $edit)))
  $editCount = Count-Matches ([System.Windows.Automation.PropertyCondition]::new($type, $edit))
  $comboCount = Count-Matches ([System.Windows.Automation.PropertyCondition]::new($type, [System.Windows.Automation.ControlType]::ComboBox))
  # Distinguish a host container from an editable filename without reporting
  # names, values, window handles or paths.
  $hostType = 'unavailable'
  $hostEdits = -1
  $hostVisibleEdits = -1
  $hostWritableEdits = -1
  $hostEnabledEdits = -1
  $hostFocusableEdits = -1
  $hostOffscreenEdits = -1
  $hostProcessEdits = -1
  $hostId1152 = -1
  $hostId1148 = -1
  $hostValue = 'unavailable'
  try {
    $hosts = $dialog.FindAll($scope, [System.Windows.Automation.PropertyCondition]::new($id, 'FileNameControlHost'))
    if ($hosts.Count -eq 1) {
      $filenameHost = $hosts[0]
      $current = $filenameHost.Current
      $hostType = if ($current.ControlType -eq $edit) { 'edit' }
        elseif ($current.ControlType -eq [System.Windows.Automation.ControlType]::ComboBox) { 'combo' }
        elseif ($current.ControlType -eq [System.Windows.Automation.ControlType]::Pane) { 'pane' }
        elseif ($current.ControlType -eq [System.Windows.Automation.ControlType]::Custom) { 'custom' }
        else { 'other' }
      $hostValue = 'unsupported'
      try {
        $pattern = $filenameHost.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
        $hostValue = if ($pattern.Current.IsReadOnly) { 'read_only' } else { 'writable' }
      } catch { }
      $children = $filenameHost.FindAll($scope, [System.Windows.Automation.PropertyCondition]::new($type, $edit))
      $hostEdits = [Math]::Min(99, $children.Count)
      $hostEnabledEdits = 0
      $hostFocusableEdits = 0
      $hostOffscreenEdits = 0
      $hostProcessEdits = 0
      $hostId1152 = 0
      $hostId1148 = 0
      $hostVisibleEdits = 0
      $hostWritableEdits = 0
      for ($i = 0; $i -lt $hostEdits; $i++) {
        try {
          $child = $children[$i]
          $state = $child.Current
          if ($state.IsEnabled) { $hostEnabledEdits++ }
          if ($state.IsKeyboardFocusable) { $hostFocusableEdits++ }
          if ($state.IsOffscreen) { $hostOffscreenEdits++ }
          if ($state.ProcessId -eq $current.ProcessId) { $hostProcessEdits++ }
          if ([string]$state.AutomationId -ceq '1152') { $hostId1152++ }
          if ([string]$state.AutomationId -ceq '1148') { $hostId1148++ }
          if ($state.IsEnabled -and -not $state.IsPassword) {
            $hostVisibleEdits++
            try {
              $pattern = $child.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
              if (-not $state.IsOffscreen -and -not $pattern.Current.IsReadOnly) { $hostWritableEdits++ }
            } catch { }
          }
        } catch { }
      }
    }
  } catch { }
  $class = 'unavailable'
  try {
    $class = switch ([string]$dialog.Current.ClassName) {
      '#32770' { 'common_dialog' }
      'ApplicationFrameWindow' { 'application_frame' }
      default { 'other' }
    }
  } catch { }
  return "class=$class host=$hostCount legacy-combo=$legacyCombo legacy-edit=$legacyEdit labelled-edit=$labelled edits=$editCount combos=$comboCount host-type=$hostType host-value=$hostValue host-edits=$hostEdits host-enabled=$hostEnabledEdits host-focusable=$hostFocusableEdits host-offscreen=$hostOffscreenEdits host-process=$hostProcessEdits host-id1152=$hostId1152 host-id1148=$hostId1148 host-visible=$hostVisibleEdits host-writable=$hostWritableEdits"
}

function Get-OmnixBoundedRawDescendants($root, [scriptblock]$firstChild, [scriptblock]$nextSibling, [int]$limit = 128) {
  # A raw UIA view may expose a filename edit omitted from the control view.
  # Bound both traversal and sibling walks. An incomplete tree is unusable.
  $queue = [System.Collections.Generic.Queue[object]]::new()
  $results = [System.Collections.Generic.List[object]]::new()
  $queue.Enqueue($root)
  while ($queue.Count -gt 0) {
    $node = $queue.Dequeue()
    $child = & $firstChild $node
    while ($null -ne $child) {
      if ($results.Count -ge $limit) { throw 'The owned dialog raw tree exceeds the review limit' }
      $results.Add($child)
      $queue.Enqueue($child)
      $child = & $nextSibling $child
    }
  }
  return $results.ToArray()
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
  # Modern shell dialogs can expose a filename host as a container whose
  # children have different IDs and names. Only inspect edits inside that
  # exact host, and reject duplicate hosts or writable fields.
  $hostCondition = [System.Windows.Automation.PropertyCondition]::new($idProperty, 'FileNameControlHost')
  $hosts = $dialog.FindAll($scope, $hostCondition)
  if ($hosts.Count -gt 1) { throw 'The owned dialog filename host is ambiguous' }
  if ($hosts.Count -eq 1) {
    $hostElement = $hosts[0]
    $hostEdits = @()
    if (Get-WritableFilenameValue $hostElement $editType) { $hostEdits += $hostElement }
    $editCondition = [System.Windows.Automation.PropertyCondition]::new($typeProperty, $editType)
    foreach ($edit in $hostElement.FindAll($scope, $editCondition)) {
      if (Get-WritableFilenameValue $edit $editType) { $hostEdits += $edit }
    }
    if ($hostEdits.Count -eq 1) { return $hostEdits[0] }
    if ($hostEdits.Count -gt 1) { throw 'The owned dialog filename host has ambiguous edits' }
    $hostCombos = @()
    if (Get-WritableFilenameValue $hostElement $comboType) { $hostCombos += $hostElement }
    $comboCondition = [System.Windows.Automation.PropertyCondition]::new($typeProperty, $comboType)
    foreach ($combo in $hostElement.FindAll($scope, $comboCondition)) {
      if (Get-WritableFilenameValue $combo $comboType) { $hostCombos += $combo }
    }
    if ($hostCombos.Count -eq 1) { return $hostCombos[0] }
    # Some shell providers expose the filename host only in the raw view.
    # Accept a unique writable Edit within that exact host and process only.
    # A partial traversal, a foreign process or an ambiguous edit fails closed.
    if ($hostCombos.Count -eq 0 -and $dialog.Current.ProcessId -gt 0 -and
        $hostElement.Current.ProcessId -eq $dialog.Current.ProcessId) {
      $walker = [System.Windows.Automation.TreeWalker]::RawViewWalker
      $raw = @(Get-OmnixBoundedRawDescendants $hostElement { param($node) $walker.GetFirstChild($node) } { param($node) $walker.GetNextSibling($node) })
      $rawEdits = @($raw | Where-Object {
        try { $_.Current.ProcessId -eq $dialog.Current.ProcessId -and (Get-WritableFilenameValue $_ $editType) }
        catch { $false }
      })
      if ($rawEdits.Count -eq 1) { return $rawEdits[0] }
    }
    throw 'The owned dialog filename host has no unique writable control'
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
    if ($candidates.Count -eq 0) {
      # The Edit's accessible name can be absent when its label is exposed
      # separately. Accept only an exact filename label inside this dialog.
      foreach ($edit in $dialog.FindAll($scope, $editCondition)) {
        try {
          $label = $edit.Current.LabeledBy
          $name = if ($label) { [string]$label.Current.Name } else { [string]$edit.Current.Name }
          if ($name -ceq 'File name:' -or $name -ceq 'File name') { Add-FilenameEdit $edit }
        } catch { }
      }
    }
  }
  if ($candidates.Count -ne 1) {
    $evidence = Get-OmnixDialogFilenameEvidence $dialog
    throw "The owned dialog filename control is unavailable or ambiguous ($evidence)"
  }
  return @($candidates.Values)[0]
}

function Set-OmnixOwnedDialogFilename([IntPtr]$owner, [IntPtr]$handle, [string]$title, [string]$path) {
  if ($handle -eq [IntPtr]::Zero -or [OmnixUiNativeWindow]::FindOwnedDialog($owner, $title) -ne $handle -or
      [OmnixUiNativeWindow]::GetForegroundWindow() -ne $handle) { throw 'The owned file dialog does not have foreground' }
  $dialog = [System.Windows.Automation.AutomationElement]::FromHandle($handle)
  if (-not $dialog -or [IntPtr]::new([int]$dialog.Current.NativeWindowHandle) -ne $handle) { throw 'The owned file dialog is unavailable' }
  try {
    $edit = Get-OmnixDialogFilenameControl $dialog
  } catch {
    # Only a failed UIA lookup may use the native control route. Never retry
    # after SetValue or an ambiguous write. The native helper independently
    # verifies the unique edit, owner chain, PID, title and foreground.
    if ($_.Exception.Message -notmatch '^The owned dialog filename (host has no unique writable control|control is unavailable or ambiguous \(host=)') { throw }
    if (-not ('OmnixOwnedDialogFilename' -as [type])) {
      Add-Type -Path (Join-Path $PSScriptRoot 'OmnixOwnedDialogFilename.cs')
    }
    if ([OmnixUiNativeWindow]::FindOwnedDialog($owner, $title) -ne $handle -or
        [OmnixUiNativeWindow]::GetForegroundWindow() -ne $handle) {
      throw 'The owned native dialog changed before filename verification'
    }
    $nativeResult = [OmnixOwnedDialogFilename]::SetVerified($owner, $handle, $title, $path)
    if ($nativeResult -ne 'verified') {
      # Fixed categories only. Never include the filename or window text.
      $category = if ($nativeResult -in @('invalid_value', 'dialog_identity', 'edit_missing', 'edit_ambiguous',
          'identity_before_write', 'write_failed', 'identity_after_write', 'read_failed', 'value_mismatch',
          'identity_after_read')) { $nativeResult } else { 'unavailable' }
      $evidence = Get-OmnixDialogFilenameEvidence $dialog
      throw "The owned native dialog filename could not be verified ($category; $evidence)"
    }
    if ([OmnixUiNativeWindow]::FindOwnedDialog($owner, $title) -ne $handle -or
        [OmnixUiNativeWindow]::GetForegroundWindow() -ne $handle) {
      throw 'The owned native dialog changed after filename verification'
    }
    return
  }
  $verified = Get-OmnixDialogFilenameControl $dialog
  if ($dialog.Current.ProcessId -le 0 -or $verified.Current.ProcessId -ne $dialog.Current.ProcessId -or
      ($edit.GetRuntimeId() -join ',') -ne ($verified.GetRuntimeId() -join ',')) {
    throw 'The owned dialog filename control changed'
  }
  $value = $verified.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
  if ([OmnixUiNativeWindow]::FindOwnedDialog($owner, $title) -ne $handle -or
      [OmnixUiNativeWindow]::GetForegroundWindow() -ne $handle) { throw 'The owned file dialog changed' }
  $value.SetValue($path)
  if ($value.Current.Value -cne $path -or [OmnixUiNativeWindow]::FindOwnedDialog($owner, $title) -ne $handle -or
      [OmnixUiNativeWindow]::GetForegroundWindow() -ne $handle) {
    throw 'The owned file dialog filename or foreground changed'
  }
}
