$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'later_page_import_diagnostic.ps1')
$digest = 'a' * 64
$exact = [pscustomobject]@{ source_sha256=$digest; offset=200; total_conversations=201; next_offset=$null;
  conversations=@([pscustomobject]@{ id='synthetic-page-row-200@200'; title='Synthetic later-page conversation'; message_count=2; import_truncated=$false; preview='PRIVATE TEST SENTINEL' }) }
if ((Get-LaterPageBackendCategory -Response $exact -ExpectedSha256 $digest) -cne 'exact_row_201') { throw 'Exact synthetic row was rejected' }
if ((Get-LaterPageBackendCategory -Response ([pscustomobject]@{ source_sha256=$digest; offset=0; total_conversations=201; conversations=@() }) -ExpectedSha256 $digest) -cne 'invalid_page_201') { throw 'Wrong page was accepted' }
if ((Get-LaterPageUiCategory -PageOne $true -PageTwo $false -NextEnabled $true -PreviousEnabled $false -Row201Selected $false -Status success -TargetForeground $false -Backend exact_row_201) -cne 'page_one_remained') { throw 'Unchanged first page was misclassified' }
if ((Get-LaterPageUiCategory -PageOne $false -PageTwo $true -NextEnabled $false -PreviousEnabled $true -Row201Selected $true -Status success -TargetForeground $true -Backend exact_row_201) -cne 'page_two_rendered_after_timeout') { throw 'Late page render was misclassified' }
if ((Get-LaterPageUiCategory -PageOne $false -PageTwo $false -NextEnabled $false -PreviousEnabled $true -Row201Selected $true -Status success -TargetForeground $true -Backend exact_row_201) -cne 'page_two_state_without_exact_counter') { throw 'Missing counter was misclassified' }
if ((Get-LaterPageUiCategory -PageOne $false -PageTwo $false -NextEnabled $false -PreviousEnabled $false -Row201Selected $false -Status error -TargetForeground $true -Backend exact_row_201) -cne 'frontend_page_request_or_validation_failed') { throw 'Page failure was misclassified' }
if ((Get-LaterPageUiCategory -PageOne $true -PageTwo $false -NextEnabled $true -PreviousEnabled $false -Row201Selected $false -Status success -TargetForeground $true -Backend invalid_page_201) -cne 'backend_fixture_unverified') { throw 'Invalid backend row was accepted' }
Write-Host 'Synthetic later-page failure classification passed; no conversation content was emitted'
