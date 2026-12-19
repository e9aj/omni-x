function Get-LaterPageBackendCategory {
  param([object]$Response, [Parameter(Mandatory)][string]$ExpectedSha256)
  if ($ExpectedSha256 -cnotmatch '^[a-f0-9]{64}$') { throw 'Later-page diagnostic expected digest is invalid' }
  if ($null -eq $Response -or $Response.source_sha256 -cne $ExpectedSha256 -or
      $Response.offset -cne 200 -or $Response.total_conversations -cne 201 -or
      $null -ne $Response.next_offset -or @($Response.conversations).Count -ne 1) { return 'invalid_page_201' }
  $row = @($Response.conversations)[0]
  if ($null -eq $row -or $row.id -cne 'synthetic-page-row-200@200' -or
      $row.title -cne 'Synthetic later-page conversation' -or
      $row.message_count -cne 2 -or $row.import_truncated -cne $false) { return 'invalid_page_201' }
  return 'exact_row_201'
}

function Get-LaterPageUiCategory {
  param([bool]$PageOne, [bool]$PageTwo, [bool]$NextEnabled, [bool]$PreviousEnabled,
        [bool]$Row201Selected, [ValidateSet('loading','error','success','unavailable')][string]$Status,
        [bool]$TargetForeground, [ValidateSet('exact_row_201','invalid_page_201','unavailable')][string]$Backend)
  if ($Backend -ne 'exact_row_201') { return 'backend_fixture_unverified' }
  if ($PageTwo -and $Row201Selected) { return 'page_two_rendered_after_timeout' }
  if ($Status -eq 'error') { return 'frontend_page_request_or_validation_failed' }
  if ($Status -eq 'loading') { return 'frontend_page_request_pending' }
  if ($PageOne -and $NextEnabled -and -not $PreviousEnabled) { return 'page_one_remained' }
  if ($PreviousEnabled -or $Row201Selected -or $Status -eq 'success') { return 'page_two_state_without_exact_counter' }
  if (-not $TargetForeground) { return 'foreground_changed_state_unavailable' }
  return 'state_unavailable'
}
