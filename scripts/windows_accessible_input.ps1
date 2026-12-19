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
