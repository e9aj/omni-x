$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'windows_workspace_apply_diagnostic.ps1')
$expected = 'Applied “Synthetic”. No agent or workflow was executed.'
foreach ($case in @(
  @{ names = @($expected); category = 'completed' },
  @{ names = @('The workspace profile could not be fully applied: private detail'); category = 'application_failed' },
  @{ names = @('Connect the local runtime before applying this workspace'); category = 'blocked' },
  @{ names = @('Saved “Synthetic”', 'private detail'); category = 'completion_not_observed' }
)) {
  if ((Get-OmnixWorkspaceApplyCategory -Names $case.names -ExpectedNotice $expected) -cne $case.category) {
    throw 'Workspace application diagnostic classification failed'
  }
}
if ((Get-OmnixWorkspaceApplyCategory -Names @($expected) -ExpectedNotice '') -cne 'unavailable') {
  throw 'Missing expected workspace notice should fail closed'
}
Write-Host 'Workspace application diagnostic checks passed'
