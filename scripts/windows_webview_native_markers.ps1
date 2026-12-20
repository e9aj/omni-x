# Read only the fixed native startup markers for the exact traced process.
# Native offsets start at BackendState construction, unlike ETW launch offsets.
function ConvertFrom-OmnixTracedNativeMarkers {
  param([string[]]$Lines, [ValidateRange(1, 2147483647)][int]$ProcessId)
  $patterns = @{
    setup = 'setup entered'
    builder_start = 'window build started'
    builder_complete = 'window build completed hidden'
    page_start = 'main page load started'
    page_finish = 'main page load finished'
    frame = 'frontend animation frame'
    chat = 'frontend chat composer ready'
  }
  $values = @{}
  foreach ($key in $patterns.Keys) { $values[$key] = -1 }
  $seen = @{}
  foreach ($line in $Lines) {
    foreach ($key in $patterns.Keys) {
      $pattern = '^pid=' + $ProcessId + ' ' + $patterns[$key] + ' elapsed_ms=([0-9]{1,6})$'
      if ($line -cmatch $pattern) {
        $value = [long]$Matches[1]
        # Duplicate or out-of-range records cannot be attributed reliably.
        if ($seen.ContainsKey($key) -or $value -gt 120000) { $values[$key] = -1 }
        else { $values[$key] = $value }
        $seen[$key] = $true
      }
    }
  }
  return $values
}

function Get-OmnixTracedNativeMarkers {
  param([string]$LogPath, [ValidateRange(1, 2147483647)][int]$ProcessId)
  # Other supervisor records can contain private details. Bound the read and
  # return only the allowlisted numeric markers, never log contents or errors.
  $empty = ConvertFrom-OmnixTracedNativeMarkers -Lines @() -ProcessId $ProcessId
  $stream = $null
  $reader = $null
  try {
    $stream = [IO.File]::Open($LogPath, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite)
    if ($stream.Length -gt 1048576) { return $empty }
    $reader = [IO.StreamReader]::new($stream, [Text.Encoding]::UTF8, $true)
    $buffer = [char[]]::new(1048577)
    $count = $reader.ReadBlock($buffer, 0, $buffer.Length)
    if ($count -gt 1048576) { return $empty }
    $lines = ([string]::new($buffer, 0, $count)) -split '\r?\n'
    if ($lines.Count -gt 8192) { return $empty }
    return ConvertFrom-OmnixTracedNativeMarkers -Lines $lines -ProcessId $ProcessId
  } catch {
    return $empty
  } finally {
    if ($reader) { $reader.Dispose() }
    elseif ($stream) { $stream.Dispose() }
  }
}

function Format-OmnixTracedNativeMarkers {
  param([hashtable]$Markers)
  function Value([long]$n) { if ($n -lt 0 -or $n -gt 120000) { return 'unavailable' }; return [string]$n }
  function Delta([long]$a, [long]$b) {
    if ($a -lt 0 -or $b -lt 0 -or $a -gt 120000 -or $b -gt 120000) { return 'unavailable' }
    if ($b -lt $a) { return 'unordered' }
    return [string]($b - $a)
  }
  return "WebView ETW native process-relative: setup_ms=$(Value $Markers.setup) builder_start_ms=$(Value $Markers.builder_start) builder_complete_ms=$(Value $Markers.builder_complete) builder_duration_ms=$(Delta $Markers.builder_start $Markers.builder_complete) page_start_ms=$(Value $Markers.page_start) page_finish_ms=$(Value $Markers.page_finish) page_duration_ms=$(Delta $Markers.page_start $Markers.page_finish) frontend_frame_ms=$(Value $Markers.frame) frontend_chat_ms=$(Value $Markers.chat) frame_to_chat_ms=$(Delta $Markers.frame $Markers.chat)"
}
