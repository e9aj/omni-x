# ControlType is defined in UIAutomationTypes, which is not necessarily
# loaded by UIAutomationClient in PowerShell 7.
Add-Type -AssemblyName UIAutomationTypes

function Get-OmnixAccessibleInput {
  param([Parameter(Mandatory)]$Window, [Parameter(Mandatory)][string]$Name)

  # Both product and control measurements require the same accessible input.
  # A caption, label or duplicate control is insufficient.
  $condition = [System.Windows.Automation.PropertyCondition]::new(
    [System.Windows.Automation.AutomationElement]::NameProperty, $Name)
  $named = $Window.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condition)
  $inputs = @(
    foreach ($candidate in $named) {
      $current = $candidate.Current
      if ($current.Name -ceq $Name -and $current.IsKeyboardFocusable -and
          ($current.ControlType -eq [System.Windows.Automation.ControlType]::Edit -or
           $current.ControlType -eq [System.Windows.Automation.ControlType]::Document)) { $candidate }
    }
  )
  if ($inputs.Count -ne 1) { return $null }
  $current = $inputs[0].Current
  if (-not $current.IsEnabled -or $current.IsOffscreen) { return $null }
  return $inputs[0]
}

function Get-OmnixAccessibleInputDiagnostic {
  param([Parameter(Mandatory)]$Window, [Parameter(Mandatory)][string]$Name)

  # Report only fixed counts for the exact synthetic control. Never return
  # accessibility names, values, text, titles or paths from the desktop tree.
  $condition = [System.Windows.Automation.PropertyCondition]::new(
    [System.Windows.Automation.AutomationElement]::NameProperty, $Name)
  $named = $Window.FindAll([System.Windows.Automation.TreeScope]::Descendants, $condition)
  $counts = @{ named = 0; edit = 0; document = 0; other = 0; focusable = 0; enabled = 0; onscreen = 0 }
  foreach ($candidate in $named) {
    if ($counts.named -ge 32) { throw 'Accessible control diagnostic exceeded its bound' }
    $current = $candidate.Current
    if ($current.Name -cne $Name) { continue }
    $counts.named++
    if ($current.ControlType -eq [System.Windows.Automation.ControlType]::Edit) { $counts.edit++ }
    elseif ($current.ControlType -eq [System.Windows.Automation.ControlType]::Document) { $counts.document++ }
    else { $counts.other++ }
    if ($current.IsKeyboardFocusable) { $counts.focusable++ }
    if ($current.IsEnabled) { $counts.enabled++ }
    if (-not $current.IsOffscreen) { $counts.onscreen++ }
  }
  return "named=$($counts.named) edit=$($counts.edit) document=$($counts.document) other=$($counts.other) focusable=$($counts.focusable) enabled=$($counts.enabled) onscreen=$($counts.onscreen)"
}
