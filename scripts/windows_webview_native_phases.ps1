function Read-OmnixNativeWebViewPhase {
  param([Parameter(Mandatory)][string[]]$Lines)
  $markers = @($Lines | Where-Object { $_ -like 'native_phase_prepare_ms=*' })
  if ($markers.Count -ne 1 -or $markers[0] -notmatch '^native_phase_prepare_ms=([0-9]{1,6}) environment_ms=([0-9]{1,6}) window_ms=([0-9]{1,6}) controller_ms=([0-9]{1,6}) total_ms=([0-9]{1,6})$') {
    throw 'Native WebView phase marker is missing or invalid'
  }
  $values = @(1..5 | ForEach-Object { [long]$Matches[$_] })
  if (($values | Where-Object { $_ -gt 90000 }).Count -or
      [math]::Abs(($values[0] + $values[1] + $values[2] + $values[3]) - $values[4]) -gt 3) {
    throw 'Native WebView phase timings are inconsistent'
  }
  [pscustomobject]@{ prepare = $values[0]; environment = $values[1]; window = $values[2]; controller = $values[3]; total = $values[4] }
}
