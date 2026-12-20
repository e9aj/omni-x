param(
  [Parameter(Mandatory)][string]$AppPath,
  [Parameter(Mandatory)][string]$SupervisorLog,
  [Parameter(Mandatory)][string]$ControlPath
)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
    -not $env:RUNNER_TEMP -or -not $env:OMNIX_IPC_TOKEN) {
  throw 'Interleaved measurement requires a disposable hosted runner'
}
. (Join-Path $PSScriptRoot 'compare_windows_startup_control.ps1')
. (Join-Path $PSScriptRoot 'windows_startup_interleaved_order.ps1')
$product = @()
$control = @()
# Each existing probe owns its fresh/same-profile pair and closes its process
# tree before returning. Alternate pair order to reduce temporal drift.
foreach ($entry in (Get-OmnixInterleavedOrder)) {
  if ($entry.kind -eq 'product') {
    $product += @(& (Join-Path $PSScriptRoot 'measure_windows_process_cold_startup.ps1') `
      -AppPath $AppPath -SupervisorLog $SupervisorLog -Round $entry.round)
  } else {
    $control += @(& (Join-Path $PSScriptRoot 'measure_windows_webview_control.ps1') `
      -ControlPath $ControlPath -Round $entry.round)
  }
}
foreach ($comparison in (Get-OmnixStartupComparison -Product $product -Control $control)) {
  $builderDelta = if ($null -eq $comparison.builder_delta_ms) { 'unavailable' } else { $comparison.builder_delta_ms }
  Write-Host "Interleaved WebView medians: $($comparison.sample); product_input_ms=$($comparison.product_input_ms); control_input_ms=$($comparison.control_input_ms); input_delta_ms=$($comparison.input_delta_ms); builder_delta_ms=$builderDelta"
}
Write-Host 'Three fixed fresh/warm pairs per application, alternating pair order. OS cache and runner load remain uncontrolled. Control input is not product acceptance.'
