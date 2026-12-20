$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot 'test_windows_startup_resources.ps1')
. (Join-Path $PSScriptRoot 'compare_windows_startup_control.ps1')
$phase = Read-OmnixWebViewPhaseMarker -Lines @(
  'control_environment_ms=4500 post_environment_builder_ms=3000',
  'control_builder_start_ms=50 control_builder_duration_ms=7510'
) -BuilderMs 7510
if ($phase.environment_ms -ne 4500 -or $phase.post_environment_builder_ms -ne 3000) {
  throw 'WebView phase calculation failed'
}
foreach ($lines in @(
    @('missing'),
    @('control_environment_ms=10 post_environment_builder_ms=20', 'control_environment_ms=10 post_environment_builder_ms=20'),
    @('control_environment_ms=9999999 post_environment_builder_ms=20'),
    @('control_environment_ms=6000 post_environment_builder_ms=2000')
  )) {
  $rejected = $false
  try { Read-OmnixWebViewPhaseMarker -Lines $lines -BuilderMs 7500 | Out-Null } catch { $rejected = $true }
  if (-not $rejected) { throw 'Invalid WebView phase timing was accepted' }
}
$product = @()
$control = @()
foreach ($round in 1..3) {
  foreach ($label in @('first-process-fresh-udf', 'second-process-same-udf')) {
    $product += [pscustomobject]@{ round = $round; sample = $label; input_ms = 1000 * $round; hidden_builder_ms = 500 * $round }
    $control += [pscustomobject]@{ round = $round; label = $label; input = 800 * $round; builder = 400 * $round }
  }
}
$comparison = @(Get-OmnixStartupComparison -Product $product -Control $control)
if ($comparison.Count -ne 2 -or $comparison[0].product_input_ms -ne 2000 -or
    $comparison[0].control_input_ms -ne 1600 -or $comparison[0].input_delta_ms -ne 400 -or
    $comparison[1].builder_delta_ms -ne 200) { throw 'Startup comparison median calculation failed' }
$product[0].hidden_builder_ms = 'unavailable'
$comparison = @(Get-OmnixStartupComparison -Product $product -Control $control)
if ($null -ne $comparison[0].builder_delta_ms -or $null -eq $comparison[1].builder_delta_ms) {
  throw 'Missing builder evidence was not reported accurately'
}
foreach ($bad in @(
    { Get-OmnixStartupComparison -Product $product[0..4] -Control $control },
    { $duplicate = @($product[0..4]) + @($product[0]); Get-OmnixStartupComparison -Product $duplicate -Control $control },
    { $invalid = @($control | ForEach-Object { [pscustomobject]@{ round = $_.round; label = $_.label; input = 90001; builder = $_.builder } }); Get-OmnixStartupComparison -Product $product -Control $invalid }
  )) {
  $rejected = $false
  try { & $bad | Out-Null } catch { $rejected = $true }
  if (-not $rejected) { throw 'Invalid startup comparison was accepted' }
}
Write-Host 'Startup control comparison synthetic checks passed'

$summaryArgs = @{
  ColdInputMs = 3000; HiddenWebviewMs = 2000; BuilderStartMs = 100
  BackendSpawnMs = 200; RoleOffsets = @('browser=100')
  PageResponseEndMs = 10; PageDomContentLoadedMs = 500; PageFirstFrameMs = 600
  PageEntryReadyMs = 400
}
$summary = & (Join-Path $PSScriptRoot 'summarise_windows_startup_phases.ps1') @summaryArgs
if (($summary -join "`n") -notmatch 'entry_ready_ms=400 response_to_entry_ms=390 entry_to_frame_ms=200') {
  throw 'WebView entry timing calculation failed'
}
$summaryArgs.PageEntryReadyMs = 501
$rejected = $false
try { & (Join-Path $PSScriptRoot 'summarise_windows_startup_phases.ps1') @summaryArgs | Out-Null } catch { $rejected = $true }
if (-not $rejected) { throw 'Unordered WebView entry marker was accepted' }
$threadSamples = @()
foreach ($round in 1..3) {
  foreach ($mode in @('inline', 'background')) {
    foreach ($label in @('first-process-fresh-udf', 'second-process-same-udf')) {
      $threadSamples += [pscustomobject]@{ round = $round; mode = $mode; label = $label; input = 1000 * $round + [int]($mode -eq 'background') * 100; builder = 500 * $round }
    }
  }
}
$threadComparison = @(Get-OmnixWebViewThreadComparison -Samples $threadSamples)
if ($threadComparison.Count -ne 2 -or $threadComparison[0].inline -ne 2000 -or $threadComparison[0].delta -ne 100) {
  throw 'WebView thread comparison median failed'
}
$rejected = $false
try { Get-OmnixWebViewThreadComparison -Samples (@($threadSamples[0..10]) + @($threadSamples[0])) | Out-Null } catch { $rejected = $true }
if (-not $rejected) { throw 'Duplicate WebView thread comparison sample was accepted' }

$overlapSamples = @()
foreach ($round in 1..3) {
  foreach ($mode in @('idle', 'overlap')) {
    $overlapSamples += [pscustomobject]@{
      round = $round; mode = $mode; label = 'first-process-fresh-udf'
      input = 1000 * $round + [int]($mode -eq 'overlap') * 100
      builder = 500 * $round; backend_launch_lead = if ($mode -eq 'overlap') { 50 } else { $null }
    }
  }
}
$overlap = Get-OmnixBackendOverlapComparison -Samples $overlapSamples
if ($overlap.idle_input -ne 2000 -or $overlap.overlap_input -ne 2100 -or $overlap.input_delta -ne 100) {
  throw 'Backend overlap comparison median failed'
}
foreach ($bad in @(
    { Get-OmnixBackendOverlapComparison -Samples $overlapSamples[0..4] },
    { Get-OmnixBackendOverlapComparison -Samples (@($overlapSamples[0..4]) + @($overlapSamples[0])) },
    { $copy = @($overlapSamples | ForEach-Object { $_.PSObject.Copy() }); $copy[1].backend_launch_lead = 2001; Get-OmnixBackendOverlapComparison -Samples $copy },
    { $copy = @($overlapSamples | ForEach-Object { $_.PSObject.Copy() }); $copy[0].backend_launch_lead = 1; Get-OmnixBackendOverlapComparison -Samples $copy }
  )) {
  $rejected = $false
  try { & $bad | Out-Null } catch { $rejected = $true }
  if (-not $rejected) { throw 'Invalid backend overlap comparison was accepted' }
}

# Exercise diagnostic projection with synthetic controls only.
. (Join-Path $PSScriptRoot 'windows_accessible_input.ps1')
Add-Type -AssemblyName UIAutomationClient
$fakeWindow = [pscustomobject]@{}
$fakeWindow | Add-Member -MemberType ScriptMethod -Name FindAll -Value {
  param($scope, $condition)
  @(
    [pscustomobject]@{ Current = [pscustomobject]@{ Name = 'Fixture'; ControlType = [System.Windows.Automation.ControlType]::Edit; IsKeyboardFocusable = $true; IsEnabled = $true; IsOffscreen = $false } },
    [pscustomobject]@{ Current = [pscustomobject]@{ Name = 'Other'; ControlType = [System.Windows.Automation.ControlType]::Document; IsKeyboardFocusable = $true; IsEnabled = $true; IsOffscreen = $false } }
  )
}
$diagnostic = Get-OmnixAccessibleInputDiagnostic -Window $fakeWindow -Name 'Fixture'
if ($diagnostic -cne 'named=1 edit=1 document=0 other=0 focusable=1 enabled=1 onscreen=1') {
  throw 'Accessible input diagnostic exposed unexpected data or counts'
}
