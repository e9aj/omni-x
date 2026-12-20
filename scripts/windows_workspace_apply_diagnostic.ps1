function Get-OmnixWorkspaceApplyCategory {
  param([string[]]$Names, [string]$ExpectedNotice)
  if (-not $ExpectedNotice -or $Names.Count -gt 10000) { return 'unavailable' }
  if ($Names -ccontains $ExpectedNotice) { return 'completed' }
  foreach ($name in $Names) {
    if ($name -like 'The workspace profile could not be fully applied:*') { return 'application_failed' }
    if ($name -like 'Wait for the active task to finish*' -or $name -like 'Connect the local runtime before applying*' -or
        $name -like 'The saved Workforce team is unavailable*' -or $name -like 'The saved workflow is unavailable*' -or
        $name -like 'The note or active task changed during review*') { return 'blocked' }
  }
  return 'completion_not_observed'
}
