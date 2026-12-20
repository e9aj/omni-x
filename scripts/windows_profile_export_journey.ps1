function Save-DesktopWorkspaceProfile([string]$controlName, [string]$path) {
  $runnerTemp = [System.IO.Path]::GetFullPath($env:RUNNER_TEMP)
  $fullPath = [System.IO.Path]::GetFullPath($path)
  if (-not $fullPath.StartsWith($runnerTemp + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase) -or
      (Test-Path -LiteralPath $fullPath)) { throw 'Profile export fixture must be a new file inside RUNNER_TEMP' }
  Refresh-DesktopWindow
  $ownerProcess = $window.Current.ProcessId
  # The export opens a native modal. Activate only the exact focused button,
  # once, so a stale WebView pointer rectangle cannot target another action.
  Invoke-ExactFocusedDesktopButton $controlName
  $root = [System.Windows.Automation.AutomationElement]::RootElement
  $dialog = $null
  for ($attempt = 0; $attempt -lt 100; $attempt++) {
    $windows = $root.FindAll([System.Windows.Automation.TreeScope]::Children,
      [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Window))
    foreach ($candidate in $windows) {
      if ($candidate.Current.ProcessId -eq $ownerProcess -and $candidate.Current.Name -ceq 'Save reviewed workspace profile as a new JSON') {
        if ($dialog) { throw 'Multiple owned profile save dialogs appeared' }
        $dialog = $candidate
      }
    }
    if ($dialog) { break }
    Start-Sleep -Milliseconds 100
  }
  if (-not $dialog) {
    $noticeClass = 'unavailable'
    foreach ($case in @(
      @{ text = 'Profile export could not be confirmed'; kind = 'export_error' },
      @{ text = 'Profile export cancelled'; kind = 'cancelled' },
      @{ text = 'Exported'; kind = 'completed_without_dialog' }
    )) {
      try { if (Find-DesktopTextContaining $case.text 1) { $noticeClass = $case.kind; break } } catch { }
    }
    throw "The owned profile save dialog did not open: notice_class=$noticeClass activation=$script:LastDesktopButtonActivation"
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
