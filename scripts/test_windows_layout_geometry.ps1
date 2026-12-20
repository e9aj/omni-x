$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'windows_layout_geometry.ps1')

# UI Automation uses physical pixels even when Win32 reports virtualised bounds.
if (-not (Test-OmnixLayoutRegionPosition 200 2100 520 0.15)) { throw 'Physical region at the threshold should pass' }
if (Test-OmnixLayoutRegionPosition 200 2100 514 0.15) { throw 'Region before the threshold should fail' }
if (Test-OmnixLayoutRegionPosition 200 0 520 0.15) { throw 'Empty root should fail' }
if (Test-OmnixLayoutRegionPosition 200 2100 ([double]::NaN) 0.15) { throw 'Invalid coordinates should fail' }
if (Test-OmnixLayoutRegionPosition 200 2100 520 1.1) { throw 'Invalid threshold should fail' }
Write-Host 'Windows layout geometry checks passed'
