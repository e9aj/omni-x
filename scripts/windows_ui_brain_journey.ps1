param(
  [Parameter(Mandatory)][IntPtr]$WindowHandle,
  [Parameter(Mandatory)][string]$Base,
  [Parameter(Mandatory)][hashtable]$Headers
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
$window = [System.Windows.Automation.AutomationElement]::FromHandle($WindowHandle)
if (-not $window) { throw 'Packaged desktop window is unavailable for UI journey' }

function Find-DesktopControl([string]$name, $type, [int]$attempts = 100) {
  $byName = [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::NameProperty, $name)
  $byType = [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::ControlTypeProperty, $type)
  $condition = [System.Windows.Automation.AndCondition]::new($byName, $byType)
  for ($attempt = 0; $attempt -lt $attempts; $attempt++) {
    $element = $window.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $condition)
    if ($element -and $element.Current.IsEnabled) { return $element }
    Start-Sleep -Milliseconds 100
  }
  throw "Packaged desktop control unavailable: $name"
}

function Invoke-DesktopButton([string]$name) {
  $button = Find-DesktopControl $name ([System.Windows.Automation.ControlType]::Button)
  $button.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
}

$notePath = 'ui-fixture/' + [guid]::NewGuid().ToString('N') + '.md'
$fixture = '# Packaged UI fixture' + "`n" + 'Created and saved through desktop controls.'
Invoke-DesktopButton 'Memory'
$pathInput = Find-DesktopControl 'New note path' ([System.Windows.Automation.ControlType]::Edit)
$pathInput.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue($notePath)
Invoke-DesktopButton 'Create note'
$selectedPath = Find-DesktopControl 'Selected note path' ([System.Windows.Automation.ControlType]::Edit)
$selectedPattern = $selectedPath.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
if ($selectedPattern.Current.Value -ne $notePath) { throw 'UI created a different note than requested' }
$editor = Find-DesktopControl 'Note content' ([System.Windows.Automation.ControlType]::Edit)
$editor.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue($fixture)
Invoke-DesktopButton 'Save note'

$saved = $false
$url = "$Base/v1/brain/note?path=$([uri]::EscapeDataString($notePath))"
for ($attempt = 0; $attempt -lt 100; $attempt++) {
  try {
    $note = Invoke-RestMethod -Uri $url -Headers $Headers -TimeoutSec 2
    if ($note.content -ceq $fixture) { $saved = $true; break }
  } catch { }
  Start-Sleep -Milliseconds 100
}
if (-not $saved) { throw 'Desktop UI note edit was not persisted' }
Invoke-DesktopButton 'Chat'
Invoke-DesktopButton 'Memory'
Start-Sleep -Milliseconds 300
$otherPath = 'ui-fixture/' + [guid]::NewGuid().ToString('N') + '.md'
$pathInput = Find-DesktopControl 'New note path' ([System.Windows.Automation.ControlType]::Edit)
$pathInput.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue($otherPath)
Invoke-DesktopButton 'Create note'
$selectedPath = Find-DesktopControl 'Selected note path' ([System.Windows.Automation.ControlType]::Edit)
$otherSelected = $false
for ($attempt = 0; $attempt -lt 100; $attempt++) {
  if ($selectedPath.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value -eq $otherPath) { $otherSelected = $true; break }
  Start-Sleep -Milliseconds 100
}
if (-not $otherSelected) { throw 'Second UI note was not selected' }
Invoke-DesktopButton $notePath
$editor = Find-DesktopControl 'Note content' ([System.Windows.Automation.ControlType]::Edit)
$reopened = $false
for ($attempt = 0; $attempt -lt 100; $attempt++) {
  $value = $editor.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value
  if ($value -ceq $fixture) { $reopened = $true; break }
  Start-Sleep -Milliseconds 100
}
if (-not $reopened) { throw 'Saved note could not be reopened in the desktop editor' }
$search = Find-DesktopControl 'Search the Brain vault' ([System.Windows.Automation.ControlType]::Edit)
$search.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).SetValue('Packaged')
Invoke-DesktopButton 'Search'
if (-not (Find-DesktopControl '1 matching notes' ([System.Windows.Automation.ControlType]::Text))) {
  throw 'Desktop search did not return the saved note'
}
Invoke-DesktopButton 'Chat'
Write-Host 'Packaged UI journey passed: navigate to Memory, create, edit, save, reopen and search an isolated note'
