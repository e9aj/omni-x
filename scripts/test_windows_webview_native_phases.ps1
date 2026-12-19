$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'windows_webview_native_phases.ps1')
$valid = 'native_phase_prepare_ms=2 environment_ms=100 window_ms=3 controller_ms=400 total_ms=506'
$phase = Read-OmnixNativeWebViewPhase -Lines @($valid)
if ($phase.environment -ne 100 -or $phase.controller -ne 400 -or $phase.total -ne 506) {
  throw 'Native WebView phase calculation failed'
}
foreach ($lines in @(
    @('missing'),
    @($valid, $valid),
    @('native_phase_prepare_ms=2 environment_ms=100 window_ms=3 controller_ms=400 total_ms=999'),
    @('native_phase_prepare_ms=2 environment_ms=9999999 window_ms=3 controller_ms=400 total_ms=506')
  )) {
  $rejected = $false
  try { Read-OmnixNativeWebViewPhase -Lines $lines | Out-Null } catch { $rejected = $true }
  if (-not $rejected) { throw 'Invalid native WebView timing accepted' }
}
