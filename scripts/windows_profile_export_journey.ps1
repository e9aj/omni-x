function Save-DesktopWorkspaceProfile([string]$controlName, [string]$path) {
  $prefix = 'Export workspace profile: '
  if (-not $controlName.StartsWith($prefix, [StringComparison]::Ordinal)) { throw 'Invalid profile export control' }
  $profileName = $controlName.Substring($prefix.Length)
  function Get-ProfileExportNotice {
    Refresh-DesktopWindow
    $elements = $window.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
    $names = [System.Collections.Generic.List[string]]::new()
    foreach ($element in $elements) {
      if ($names.Count -ge 10001) { return 'unavailable' }
      try { $names.Add([string]$element.Current.Name) } catch { }
    }
    return Get-OmnixProfileExportNoticeCategory -Names ($names.ToArray()) -ExpectedName $profileName
  }
  $runnerTemp = [System.IO.Path]::GetFullPath($env:RUNNER_TEMP)
  $fullPath = [System.IO.Path]::GetFullPath($path)
  if (-not $fullPath.StartsWith($runnerTemp + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase) -or
      (Test-Path -LiteralPath $fullPath)) { throw 'Profile export fixture must be a new file inside RUNNER_TEMP' }
  Refresh-DesktopWindow
  if ((Get-ProfileExportNotice) -eq 'completed_without_dialog') { throw 'Profile export already has a stale completion notice' }
  # The export opens a native modal. Activate only the exact focused button,
  # once, so a stale WebView pointer rectangle cannot target another action.
  Invoke-ExactFocusedDesktopButton $controlName
  $dialog = $null
  for ($attempt = 0; $attempt -lt 100; $attempt++) {
    $handle = [OmnixUiNativeWindow]::FindOwnedDialog($WindowHandle, 'Save reviewed workspace profile as a new JSON')
    if ($handle -ne [IntPtr]::Zero) {
      $dialog = [System.Windows.Automation.AutomationElement]::FromHandle($handle)
      if (-not $dialog -or [IntPtr]::new([int]$dialog.Current.NativeWindowHandle) -ne $handle) { throw 'Owned profile save dialog is unavailable' }
      break
    }
    Start-Sleep -Milliseconds 100
  }
  if (-not $dialog) {
    $noticeClass = try { Get-ProfileExportNotice } catch { 'unavailable' }
    $ownership = [OmnixUiNativeWindow]::OwnedDialogEvidence($WindowHandle, 'Save reviewed workspace profile as a new JSON')
    throw "The owned profile save dialog did not open: notice_class=$noticeClass ownership=$ownership activation=$script:LastDesktopButtonActivation"
  }
  $dialogHandle = [IntPtr]::new($dialog.Current.NativeWindowHandle)
  if ($dialogHandle -eq [IntPtr]::Zero -or [OmnixUiNativeWindow]::GetForegroundWindow() -ne $dialogHandle) {
    throw 'The profile save dialog does not own foreground'
  }
  $filename = $dialog.FindFirst([System.Windows.Automation.TreeScope]::Descendants,
    [System.Windows.Automation.AndCondition]::new(
      [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::NameProperty, 'File name:'),
      [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Edit)))
  if (-not $filename) { throw 'Profile save filename field is unavailable' }
  $value = $filename.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
  $value.SetValue($fullPath)
  if ($value.Current.Value -cne $fullPath -or [OmnixUiNativeWindow]::GetForegroundWindow() -ne $dialogHandle) {
    throw 'Profile save filename or foreground changed'
  }
  $save = $dialog.FindFirst([System.Windows.Automation.TreeScope]::Descendants,
    [System.Windows.Automation.AndCondition]::new(
      [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::NameProperty, 'Save'),
      [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)))
  if (-not $save -or -not $save.Current.IsEnabled -or [OmnixUiNativeWindow]::GetForegroundWindow() -ne $dialogHandle) {
    throw 'The verified profile save control is unavailable'
  }
  $save.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
  for ($attempt = 0; $attempt -lt 100; $attempt++) {
    if (Test-Path -LiteralPath $fullPath -PathType Leaf) { return }
    Start-Sleep -Milliseconds 100
  }
  throw 'The profile export file was not created'
}
