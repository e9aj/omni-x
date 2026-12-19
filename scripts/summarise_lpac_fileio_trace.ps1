param([Parameter(Mandatory)][string]$TracePath,
      [Parameter(Mandatory)][string]$PidFile)

$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $TracePath -PathType Leaf)) { throw 'LPAC File I/O trace is unavailable' }
if (-not (Test-Path -LiteralPath $PidFile -PathType Leaf)) {
  Write-Host 'LPAC File I/O trace has no recorded worker PIDs; no loader cause is inferred.'
  exit 0
}
$workerPids = [System.Collections.Generic.HashSet[int]]::new()
foreach ($line in (Get-Content -LiteralPath $PidFile -TotalCount 4)) {
  $pidValue = 0
  if ([int]::TryParse($line, [ref]$pidValue) -and $pidValue -gt 0) { [void]$workerPids.Add($pidValue) }
}
if ($workerPids.Count -eq 0) { Write-Host 'LPAC File I/O trace has no valid worker PIDs; no loader cause is inferred.'; exit 0 }

# The trace is short and remains on the disposable runner. Never print paths,
# raw ETL events, command lines or source data to a public workflow log.
$pending = @{}
$failures = @{}
$eventsRead = 0
$workerEvents = 0
$workerCreatesWithIrp = 0
$workerCreatesWithPath = 0
$matchedCompletions = 0
$matchedStatuses = 0
$positionalCreates = 0
$positionalCompletions = 0
$workerShapes = @{}
$limit = 300000
$lastEventId = 0
# WPR can emit Microsoft-Windows-Kernel-File manifest events (12/24) rather
# than the older NT Kernel Logger MOF events (64/76 or 100060/100073).
$xpath = '*[System[(EventID=12 or EventID=24 or EventID=64 or EventID=76 or EventID=100060 or EventID=100073 or Opcode=64 or Opcode=76)]]'
try {
  # Ask the ETL reader for only create/close events before applying the
  # bounded cap. The unfiltered hosted trace previously hit 200,000 unrelated
  # events, which could hide a later worker load failure.
  Get-WinEvent -Path $TracePath -Oldest -FilterXPath $xpath -MaxEvents $limit -ErrorAction Stop | ForEach-Object {
    $eventsRead++
    $lastEventId = [int]$_.Id
    # The manifest provider uses event IDs 12/24. The older MOF kernel trace
    # uses 100060/100073 (or the corresponding 64/76 event type values).
    $provider = [string]$_.ProviderName
    $modern = $provider -eq 'Microsoft-Windows-Kernel-File'
    $legacy = $provider -in @('Windows Kernel Trace', 'NT Kernel Logger')
    # WPR's hosted trace exposed the older file events by opcode, with IDs
    # that did not match the manifest IDs. Record a safe provider/event shape
    # for worker PIDs before rejecting unrelated opcode collisions.
    if ($workerPids.Contains([int]$_.ProcessId)) {
      $providerLabel = if ($provider -match '^[A-Za-z0-9_. -]{1,80}$') { $provider } else { 'unclassified' }
      $shape = "provider=$providerLabel/id=$($_.Id)/opcode=$($_.Opcode)/properties=$($_.Properties.Count)"
      $workerShapes[$shape] = 1 + [int]$workerShapes[$shape]
    }
    if (-not ($modern -or $legacy)) { return }
    $kind = if (($_.Id -in @(12, 64, 100060)) -or $_.Opcode -eq 64) { 64 }
            elseif (($_.Id -in @(24, 76, 100073)) -or $_.Opcode -eq 76) { 76 }
            else { 0 }
    if (-not $kind) { return }
    if ($kind -eq 64) {
      if (-not $workerPids.Contains([int]$_.ProcessId)) { return }
      $workerEvents++
      $irp = $null; $openPath = $null
      $xmlDataCount = 0
      # WPR's kernel MOF events on hosted Windows can expose Data without
      # names. The documented FileIo_Create order is IrpPtr at 0 and OpenPath
      # at 6; use only those two fields and never emit the full path.
      if ($_.Properties.Count -ge 7) {
        $irp = [string]$_.Properties[0].Value
        $openPath = [string]$_.Properties[6].Value
        $positionalCreates++
      } else {
        $record = [xml]$_.ToXml()
        $data = @($record.SelectNodes("//*[local-name()='Data']"))
        $xmlDataCount = $data.Count
        foreach ($field in $data) {
          if ($field.GetAttribute('Name') -in @('IrpPtr', 'Irp')) { $irp = $field.InnerText }
          if ($field.GetAttribute('Name') -in @('OpenPath', 'FileName')) { $openPath = $field.InnerText }
        }
        if (-not $irp -and $data.Count -ge 7) { $irp = $data[0].InnerText; $openPath = $data[6].InnerText }
      }
      if ($xmlDataCount -gt 0) {
        $shape = "provider=$provider/id=$($_.Id)/opcode=$($_.Opcode)/xml_data=$xmlDataCount"
        $workerShapes[$shape] = 1 + [int]$workerShapes[$shape]
      }
      if (-not $irp) { return }
      $workerCreatesWithIrp++
      if ($openPath) { $workerCreatesWithPath++ }
      $candidate = [System.IO.Path]::GetFileName($openPath)
      if ($candidate -and $candidate.Length -le 80 -and $candidate -match '^[A-Za-z0-9_.-]+\.(dll|pyd|exe)$') {
        if ($pending.Count -lt 20000) { $pending[$irp] = $candidate.ToLowerInvariant() }
      }
      return
    }
    # FileIo_OpEnd is linked to FileIo_Create by IrpPtr. Its event-header PID
    # need not identify the initiating worker, so never filter it by PID here.
    $irp = $null; $raw = $null
    # FileIo_OpEnd order is IrpPtr at 0 and NtStatus at 2. This also avoids
    # XML conversion for tens of thousands of unrelated completion events.
    if ($_.Properties.Count -ge 3) {
      $irp = [string]$_.Properties[0].Value
      $raw = [string]$_.Properties[2].Value
      $positionalCompletions++
    } else {
      $record = [xml]$_.ToXml()
      $data = @($record.SelectNodes("//*[local-name()='Data']"))
      foreach ($field in $data) {
        if ($field.GetAttribute('Name') -in @('IrpPtr', 'Irp')) { $irp = $field.InnerText }
        if ($field.GetAttribute('Name') -in @('NtStatus', 'Status')) { $raw = $field.InnerText }
      }
      if (-not $irp -and $data.Count -ge 3) { $irp = $data[0].InnerText; $raw = $data[2].InnerText }
    }
    if (-not $irp) { return }
    $candidate = $pending[$irp]
    [void]$pending.Remove($irp)
    if (-not $candidate) { return }
    $matchedCompletions++
    if (-not $raw) { return }
    $matchedStatuses++
    try {
      $status = if ($raw.StartsWith('0x', [StringComparison]::OrdinalIgnoreCase)) {
        [Convert]::ToUInt32($raw.Substring(2), 16)
      } else { [uint32]([int64]::Parse($raw) -band [int64]0xffffffff) }
    } catch { return }
    if (($status -band [uint32]3221225472) -ne [uint32]3221225472) { return }
    $key = '{0} status=0x{1:x8}' -f $candidate, $status
    $failures[$key] = 1 + [int]$failures[$key]
  }
} catch {
  # Error messages from ETL readers can contain the trace path. Emit only
  # structured error identity and counts, never exception text or raw events.
  $errorType = $_.Exception.GetType().Name
  $errorId = [string]$_.FullyQualifiedErrorId
  if ($errorId -notmatch '^[A-Za-z0-9.,_-]{1,120}$') { $errorId = 'unavailable' }
  $errorCode = '0x{0:x8}' -f [BitConverter]::ToUInt32([BitConverter]::GetBytes([int32]$_.Exception.HResult), 0)
  Write-Host "LPAC File I/O decoder error: type=$errorType id=$errorId hresult=$errorCode events_read=$eventsRead worker_file_events=$workerEvents last_event_id=$lastEventId; no loader cause is inferred."
  exit 0
}

Write-Host "LPAC File I/O trace: worker_pids=$($workerPids.Count) filtered_candidate_events=$eventsRead worker_file_events=$workerEvents worker_creates_with_irp=$workerCreatesWithIrp worker_creates_with_path=$workerCreatesWithPath positional_creates=$positionalCreates positional_completions=$positionalCompletions matched_image_completions=$matchedCompletions matched_statuses=$matchedStatuses capped=$($eventsRead -ge $limit) candidate_failure_kinds=$($failures.Count)"
$workerShapes.GetEnumerator() | Sort-Object Value -Descending | Select-Object -First 8 | ForEach-Object {
  Write-Host ('LPAC worker File I/O shape: {0} count={1}' -f $_.Key, $_.Value)
}
$failures.GetEnumerator() | Sort-Object Value -Descending | Select-Object -First 30 | ForEach-Object {
  Write-Host ('LPAC loader candidate: {0} count={1}' -f $_.Key, $_.Value)
}
Write-Host 'Candidate failures are limited to the recorded worker PIDs; missing or uncorrelated ETW events do not prove a capability is sufficient.'
