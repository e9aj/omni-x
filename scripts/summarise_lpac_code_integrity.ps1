param([Parameter(Mandatory)][string]$StartUtc,
      [string]$PidFile)

$ErrorActionPreference = 'Stop'
$logName = 'Microsoft-Windows-CodeIntegrity/Operational'
$eventIds = @(3004, 3033, 3065, 3066, 3077, 3089, 5038)
$maxEvents = 2000
$workerPids = [System.Collections.Generic.HashSet[int]]::new()
if ($PidFile -and (Test-Path -LiteralPath $PidFile -PathType Leaf)) {
  foreach ($line in (Get-Content -LiteralPath $PidFile -TotalCount 4)) {
    $pidValue = 0
    if ([int]::TryParse($line, [ref]$pidValue) -and $pidValue -gt 0) { [void]$workerPids.Add($pidValue) }
  }
}

try {
  $start = [DateTimeOffset]::Parse($StartUtc, [Globalization.CultureInfo]::InvariantCulture).UtcDateTime
  $end = [DateTime]::UtcNow
  if ($start -gt $end -or ($end - $start).TotalMinutes -gt 20) { throw 'invalid trace window' }
  $events = @(Get-WinEvent -FilterHashtable @{
    LogName = $logName
    StartTime = $start
    EndTime = $end
    Id = $eventIds
  } -MaxEvents $maxEvents -ErrorAction Stop)
} catch {
  Write-Host 'LPAC Code Integrity events unavailable in this bounded runner window; no loader cause is inferred.'
  exit 0
}

$matched = @{}
$count = 0
foreach ($event in $events) {
  try {
    # Read XML in memory only. Never print event messages, paths, user names,
    # policy data or full XML to a public workflow log.
    $xml = [xml]$event.ToXml()
    $values = @($xml.SelectNodes("//*[local-name()='Data']") |
      ForEach-Object { $_.InnerText })
    $execution = $xml.SelectSingleNode("//*[local-name()='System']/*[local-name()='Execution']")
    $eventPid = 0
    $pidMatches = $execution -and [int]::TryParse($execution.GetAttribute('ProcessID'), [ref]$eventPid) -and
      $workerPids.Contains($eventPid)
    $nameMatches = @($values | Where-Object { $_ -match '(?i)(^|[\\/])omnix-backend\.exe($|[\s"''])' }).Count -gt 0
    if (-not ($pidMatches -or $nameMatches)) { continue }
    $count++
    $modules = @($values | ForEach-Object {
      $leaf = ($_ -split '[\\/]')[-1].Trim(' ', '"', "'")
      if ($leaf.Length -le 80 -and $leaf -match '^[A-Za-z0-9_.-]+\.(dll|pyd|exe)$') { $leaf.ToLowerInvariant() }
    } | Sort-Object -Unique)
    if (-not $modules) { $modules = @('module-unavailable') }
    foreach ($module in $modules) {
      $key = 'id={0} module={1}' -f $event.Id, $module
      $matched[$key] = 1 + [int]$matched[$key]
    }
  } catch {
    # Individual malformed events do not weaken the packaged worker checks.
  }
}

Write-Host "LPAC Code Integrity: events_read=$($events.Count) matching_worker=$count capped=$($events.Count -ge $maxEvents) candidate_kinds=$($matched.Count)"
$matched.GetEnumerator() | Sort-Object Value -Descending | Select-Object -First 30 | ForEach-Object {
  Write-Host ('LPAC image policy candidate: {0} count={1}' -f $_.Key, $_.Value)
}
Write-Host 'No matching event does not prove the Python image or its dependencies are accessible to LPAC.'
