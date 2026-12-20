. (Join-Path $PSScriptRoot 'windows_pointer_occlusion.ps1')

if (-not (Test-OmnixStickyHeaderRecovery $false $true 60)) { throw 'Expected in-window header recovery' }
foreach ($case in @(
  @($true, $true, 60),
  @($false, $false, 60),
  @($false, $true, -1),
  @($false, $true, 120)
)) {
  if (Test-OmnixStickyHeaderRecovery $case[0] $case[1] $case[2]) {
    throw 'Unsafe pointer recovery was accepted'
  }
}
Write-Host 'Pointer occlusion geometry checks passed'
