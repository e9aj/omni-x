$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'windows_profile_export_diagnostic.ps1')
$success = 'Exported “Synthetic” without provider, account, path or team identifiers.'
$cases = @(
  @{ names = @('Exported profile files contain appearance preferences only.'); expected = 'completion_not_observed' }
  @{ names = @('Exported “Other” without provider, account, path or team identifiers.'); expected = 'completion_not_observed' }
  @{ names = @('Opening the local profile save dialog…'); expected = 'opening' }
  @{ names = @($success); expected = 'completed_without_dialog' }
  @{ names = @('Profile export cancelled. No file was created.'); expected = 'cancelled' }
  @{ names = @('Profile export could not be confirmed. Check the selected destination.'); expected = 'export_error' }
)
foreach ($case in $cases) {
  if ((Get-OmnixProfileExportNoticeCategory -Names $case.names -ExpectedName 'Synthetic') -cne $case.expected) {
    throw "Unexpected profile export category: $($case.expected)"
  }
}
if ((Get-OmnixProfileExportNoticeCategory -Names @($success) -ExpectedName '') -cne 'unavailable') { throw 'Invalid name accepted' }
Write-Host 'Profile export diagnostic tests passed'
