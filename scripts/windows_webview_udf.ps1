function Test-OmnixWebViewUserDataDirectory {
  param([string]$CommandLine, [string]$ExpectedDirectory)
  if ([string]::IsNullOrWhiteSpace($CommandLine) -or [string]::IsNullOrWhiteSpace($ExpectedDirectory)) { return $false }
  $match = [regex]::Match($CommandLine, '(?:^|\s)--user-data-dir=(?:"([^"]+)"|(\S+))')
  if (-not $match.Success) { return $false }
  $candidate = if ($match.Groups[1].Success) { $match.Groups[1].Value } else { $match.Groups[2].Value }
  try {
    if (-not [IO.Path]::IsPathRooted($candidate) -or $candidate -match '(?:^|[\\/])\.\.(?:[\\/]|$)') { return $false }
    $actual = [IO.Path]::GetFullPath($candidate).TrimEnd('\', '/')
    $expected = [IO.Path]::GetFullPath($ExpectedDirectory).TrimEnd('\', '/')
    # WebView2 may use its fixed browser-data child beneath the supplied folder.
    $browserData = [IO.Path]::GetFullPath((Join-Path $expected 'EBWebView')).TrimEnd('\', '/')
    return [string]::Equals($actual, $expected, [StringComparison]::OrdinalIgnoreCase) -or
      [string]::Equals($actual, $browserData, [StringComparison]::OrdinalIgnoreCase)
  } catch { return $false }
}
