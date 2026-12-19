$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
. (Join-Path $PSScriptRoot 'windows_accessible_input.ps1')

function New-FixtureInput($type, $name, $enabled, $visible, $focusable) {
  [pscustomobject]@{ Current = [pscustomobject]@{
    ControlType = $type; Name = $name; IsEnabled = $enabled
    IsOffscreen = -not $visible; IsKeyboardFocusable = $focusable
  } }
}

$window = [pscustomobject]@{ Candidates = @() }
$window | Add-Member -MemberType ScriptMethod -Name FindAll -Value { param($scope, $condition) $this.Candidates }
$edit = [System.Windows.Automation.ControlType]::Edit
$document = [System.Windows.Automation.ControlType]::Document
$label = [System.Windows.Automation.ControlType]::Text
foreach ($type in @($edit, $document)) {
  $window.Candidates = @(New-FixtureInput $type 'Input' $true $true $true)
  if (-not (Get-OmnixAccessibleInput $window 'Input')) { throw 'Focusable input was rejected' }
}
foreach ($candidates in @(
  ,@(New-FixtureInput $label 'Input' $true $true $true)
  ,@(New-FixtureInput $edit 'input' $true $true $true)
  ,@(New-FixtureInput $edit 'Input' $false $true $true)
  ,@(New-FixtureInput $edit 'Input' $true $false $true)
  ,@(New-FixtureInput $edit 'Input' $true $true $false)
  ,@((New-FixtureInput $edit 'Input' $true $true $true), (New-FixtureInput $document 'Input' $true $true $true))
)) {
  $window.Candidates = $candidates
  if (Get-OmnixAccessibleInput $window 'Input') { throw 'Invalid or ambiguous input was accepted' }
}
Write-Host 'Accessible input observer synthetic checks passed'
