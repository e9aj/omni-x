param(
  [Parameter(Mandatory = $true)][string]$TracePath,
  [Parameter(Mandatory = $true)][string]$PidFile
)

# The short, disposable ETL stays on the hosted runner. Never emit event
# messages, payload values, image paths, process command lines or account data.
$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $TracePath -PathType Leaf) -or
    -not (Test-Path -LiteralPath $PidFile -PathType Leaf)) {
  Write-Host 'LPAC Code Integrity ETW trace or actual worker PID list unavailable; no policy cause is inferred.'
  exit 0
}
$workerPids = [Collections.Generic.HashSet[int]]::new()
foreach ($line in @(Get-Content -LiteralPath $PidFile -TotalCount 4)) {
  $candidate = 0
  if ([int]::TryParse($line, [ref]$candidate) -and $candidate -gt 0) { [void]$workerPids.Add($candidate) }
}
if ($workerPids.Count -eq 0) {
  Write-Host 'LPAC Code Integrity ETW has no actual worker PIDs; no policy cause is inferred.'
  exit 0
}
try {
  # ETL records can only be read oldest first. Without -Oldest, Get-WinEvent
  # rejects the trace before any event is decoded on the hosted runner.
  $events = @(Get-WinEvent -Path $TracePath -Oldest -MaxEvents 5000 -ErrorAction Stop)
} catch {
  $code = [int]$_.Exception.HResult
  Write-Host "LPAC Code Integrity ETW events could not be decoded (HRESULT=$code); no policy cause is inferred."
  exit 0
}
$providerEvents = @($events | Where-Object { $_.ProviderName -ceq 'Microsoft-Windows-CodeIntegrity' })
$workerEvents = @($providerEvents | Where-Object { $workerPids.Contains([int]$_.ProcessId) })
$ids = @($workerEvents | Group-Object Id | Sort-Object Count -Descending | Select-Object -First 12 |
  ForEach-Object { "id=$([int]$_.Name) count=$($_.Count)" })
Write-Host "LPAC Code Integrity ETW: worker_pids=$($workerPids.Count) events_read=$($events.Count) provider_events=$($providerEvents.Count) worker_header_pid_events=$($workerEvents.Count) capped=$($events.Count -ge 5000)"
foreach ($item in $ids) { Write-Host "LPAC Code Integrity ETW worker event: $item" }
# Some policy events use a system header PID even when their payload names a
# different process. Show event IDs for the short entire trace, without any
# path, message or account fields, before deciding whether deeper correlation
# is justified.
foreach ($group in @($providerEvents | Group-Object Id | Sort-Object Count -Descending | Select-Object -First 12)) {
  Write-Host "LPAC Code Integrity ETW provider event: id=$([int]$group.Name) count=$($group.Count)"
}
function Get-FixedEventData($event, [string]$field) {
  try {
    $xml = [xml]$event.ToXml()
    foreach ($node in $xml.SelectNodes('//*[local-name()="EventData"]/*[local-name()="Data"]')) {
      if ($node.GetAttribute('Name') -ceq $field) { return [string]$node.InnerText }
    }
  } catch { }
  return ''
}
$fileClasses = @{}
$cacheStatuses = @{}
foreach ($event in $workerEvents) {
  if ($event.Id -eq 3040) {
    $name = Get-FixedEventData $event 'FileNameBuffer'
    $class = if ($name -match '(?i)[\\/]python313\.dll$') { 'python_runtime' }
      elseif ($name -match '(?i)[\\/]omnix-backend\.exe$') { 'worker_executable' }
      else { 'other_or_unavailable' }
    $fileClasses[$class] = 1 + [int]$fileClasses[$class]
  }
  if ($event.Id -eq 3041) {
    $raw = Get-FixedEventData $event 'Status'
    $status = 'unavailable'
    if ($raw -match '^0[xX][0-9a-fA-F]{1,8}$') {
      try { $status = '0x{0:x8}' -f [Convert]::ToUInt32($raw.Substring(2), 16) } catch { }
    } else {
      $number = [uint32]0
      if ([uint32]::TryParse($raw, [ref]$number)) { $status = '0x{0:x8}' -f $number }
    }
    $cacheStatuses[$status] = 1 + [int]$cacheStatuses[$status]
  }
}
foreach ($class in @($fileClasses.Keys | Sort-Object)) {
  Write-Host "LPAC Code Integrity ETW cache lookup: file_class=$class count=$($fileClasses[$class])"
}
foreach ($status in @($cacheStatuses.Keys | Sort-Object)) {
  Write-Host "LPAC Code Integrity ETW cache result: status=$status count=$($cacheStatuses[$status])"
}
Write-Host 'An empty or unmatched trace does not prove that the Windows loader permitted the image.'
