$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'compare_windows_startup_control.ps1')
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
