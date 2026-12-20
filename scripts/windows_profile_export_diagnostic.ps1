function Get-OmnixProfileExportNoticeCategory {
  param([string[]]$Names, [string]$ExpectedName)
  if ([string]::IsNullOrWhiteSpace($ExpectedName) -or $ExpectedName.Length -gt 50 -or
      $ExpectedName -match '[\x00-\x1f\x7f]' -or $Names.Count -gt 10000) { return 'unavailable' }
  # Match complete accessible status names. The page also contains the word
  # "Exported" in its static explanation, which proves no action occurred.
  $success = 'Exported “{0}” without provider, account, path or team identifiers.' -f $ExpectedName
  if ($Names -ccontains $success) { return 'completed_without_dialog' }
  if ($Names -ccontains 'Profile export cancelled. No file was created.') { return 'cancelled' }
  if ($Names -ccontains 'Profile export could not be confirmed. Check the destination before retrying. Choose a new .json file in a local folder without redirects.') { return 'export_error' }
  if ($Names -ccontains 'Profile export could not be confirmed. Check the selected destination.') { return 'export_error' }
  if ($Names -ccontains 'Opening the local profile save dialog…') { return 'opening' }
  return 'completion_not_observed'
}
