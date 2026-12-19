param([Parameter(Mandatory)][string]$StartUtc,
      [string]$PidFile)

# Read only the existing AppLocker EXE/DLL log. Never emit event XML, paths,
# user identifiers, rule details or messages from this public CI diagnostic.
$ErrorActionPreference = 'Stop'
$workerPids = [System.Collections.Generic.HashSet[int]]::new()
if ($PidFile -and (Test-Path -LiteralPath $PidFile -PathType Leaf)) {
  foreach ($line in (Get-Content -LiteralPath $PidFile -TotalCount 4)) {
    $value = 0
    if ([int]::TryParse($line, [ref]$value) -and $value -gt 0) { [void]$workerPids.Add($value) }
  }
}
if ($workerPids.Count -eq 0) {
  Write-Host 'LPAC AppLocker: no exact worker PIDs; no loader cause is inferred.'
  exit 0
}
try {
  $start = [DateTimeOffset]::Parse($StartUtc, [Globalization.CultureInfo]::InvariantCulture).UtcDateTime
  $end = [DateTime]::UtcNow
  if ($start -gt $end -or ($end - $start).TotalMinutes -gt 20) { throw 'invalid trace window' }
  $maxEvents = 1000
  $events = @(Get-WinEvent -FilterHashtable @{
    LogName = 'Microsoft-Windows-AppLocker/EXE and DLL'
    StartTime = $start
    EndTime = $end
    Id = @(8003, 8004)
  } -MaxEvents $maxEvents -ErrorAction Stop)
} catch {
  Write-Host 'LPAC AppLocker events unavailable or empty in this bounded runner window; no loader cause is inferred.'
  exit 0
}

$matched = @{}
$matchedCount = 0
$malformed = 0
foreach ($event in $events) {
  try {
    if ($event.Id -notin @(8003, 8004)) { continue }
    $raw = $event.ToXml()
    if (-not [string]::IsNullOrEmpty($raw) -and $raw.Length -le 65536) {
      $settings = [System.Xml.XmlReaderSettings]::new()
      $settings.DtdProcessing = [System.Xml.DtdProcessing]::Prohibit
      $settings.XmlResolver = $null
      $settings.MaxCharactersInDocument = 65536
      $reader = [System.Xml.XmlReader]::Create([System.IO.StringReader]::new($raw), $settings)
      try {
        $xml = [System.Xml.XmlDocument]::new()
        $xml.XmlResolver = $null
        $xml.Load($reader)
      } finally { $reader.Dispose() }
    } else { throw 'invalid event size' }
    $pidNode = $xml.SelectSingleNode("//*[local-name()='UserData']//*[local-name()='TargetProcessId']")
    $value = 0
    if (-not $pidNode -or -not [int]::TryParse($pidNode.InnerText, [ref]$value) -or -not $workerPids.Contains($value)) { continue }
    $matchedCount++
    $pathNode = $xml.SelectSingleNode("//*[local-name()='UserData']//*[local-name()='FullFilePath']")
    if (-not $pathNode) { $pathNode = $xml.SelectSingleNode("//*[local-name()='UserData']//*[local-name()='FilePath']") }
    $leaf = if ($pathNode) { ($pathNode.InnerText -split '[\\/]')[-1] } else { '' }
    $class = if ($leaf -ieq 'python313.dll') { 'python_runtime' }
             elseif ($leaf -match '(?i)\.pyd$') { 'python_extension' }
             elseif ($leaf -match '(?i)\.dll$') { 'other_dll' }
             elseif ($leaf -match '(?i)\.exe$') { 'executable' }
             else { 'unknown' }
    $disposition = if ($event.Id -eq 8004) { 'enforced_block' } else { 'audit_only' }
    $key = "$disposition/$class"
    $matched[$key] = 1 + [int]$matched[$key]
  } catch {
    $malformed++
  }
}
Write-Host "LPAC AppLocker: events_read=$($events.Count) pid_correlated_events=$matchedCount malformed_or_oversized=$malformed capped=$($events.Count -ge $maxEvents)"
foreach ($item in ($matched.GetEnumerator() | Sort-Object Key)) {
  Write-Host ('LPAC AppLocker category: {0} count={1}' -f $item.Key, $item.Value)
}
Write-Host 'PID reuse or missing events can prevent exact attribution; no matching AppLocker event does not prove loader access.'
