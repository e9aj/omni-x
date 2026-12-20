$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
. (Join-Path $PSScriptRoot 'windows_profile_export_diagnostic.ps1')

function New-FilenameEdit($id, $enabled = $true, $readOnly = $false) {
  $edit = [pscustomobject]@{
    Id = $id; ReadOnly = $readOnly
    Current = [pscustomobject]@{ IsEnabled = $enabled; IsOffscreen = $false; ControlType = [System.Windows.Automation.ControlType]::Edit }
  }
  $edit | Add-Member ScriptMethod GetRuntimeId { return @(1, $this.Id) }
  $edit | Add-Member ScriptMethod GetCurrentPattern { param($pattern) [pscustomobject]@{ Current = [pscustomobject]@{ IsReadOnly = $this.ReadOnly } } }
  return $edit
}

function New-FilenameDialog($direct, $combo, $named) {
  $dialog = [pscustomobject]@{ Direct = $direct; Combo = $combo; Named = $named }
  $dialog | Add-Member ScriptMethod FindAll {
    param($scope, $condition)
    $parts = $condition.GetConditions()
    if ($parts[0].Value -eq '1152') { return $this.Direct }
    if ($parts[0].Value -eq '1148') { return $this.Combo }
    if ($parts[0].Value -eq 'File name:' -and $parts[1].Value -eq [System.Windows.Automation.ControlType]::Edit.Id) { return $this.Named }
    return @()
  }
  return $dialog
}

function New-FilenameCombo($edits) {
  $combo = [pscustomobject]@{ Edits = $edits }
  $combo | Add-Member ScriptMethod FindAll { param($scope, $condition) return $this.Edits }
  return $combo
}

$first = New-FilenameEdit 1
$second = New-FilenameEdit 2
$combo = New-FilenameCombo @($first)
if ((Get-OmnixDialogFilenameControl (New-FilenameDialog @($first) @($combo) @())).Id -ne 1) { throw 'Documented control or deduplication failed' }
if ((Get-OmnixDialogFilenameControl (New-FilenameDialog @() @() @($second))).Id -ne 2) { throw 'Named edit fallback failed' }
foreach ($dialog in @(
  (New-FilenameDialog @($first, $second) @() @()),
  (New-FilenameDialog @((New-FilenameEdit 3 $false), (New-FilenameEdit 4 $true $true)) @() @()),
  (New-FilenameDialog @() @() @())
)) {
  $rejected = $false
  try { [void](Get-OmnixDialogFilenameControl $dialog) } catch { $rejected = $true }
  if (-not $rejected) { throw 'Ambiguous or unavailable filename control was accepted' }
}
Write-Host 'Owned dialog filename selection checks passed'
