param([Parameter(Mandatory)][string]$TracePath,
      [Parameter(Mandatory)][string]$PidFile)

$ErrorActionPreference = 'Stop'
if (-not (Test-Path -LiteralPath $TracePath -PathType Leaf) -or
    -not (Test-Path -LiteralPath $PidFile -PathType Leaf)) {
  Write-Host 'LPAC registry trace or worker PID list unavailable; no registry cause is inferred.'
  exit 0
}
$workerPids = [System.Collections.Generic.HashSet[int]]::new()
foreach ($line in (Get-Content -LiteralPath $PidFile -TotalCount 4)) {
  $pidValue = 0
  if ([int]::TryParse($line, [ref]$pidValue) -and $pidValue -gt 0) { [void]$workerPids.Add($pidValue) }
}
if ($workerPids.Count -eq 0) { Write-Host 'LPAC registry trace has no valid worker PIDs.'; exit 0 }

$limit = 300000
$eventsRead = 0
$registryEvents = 0
$registryFieldEvents = 0
$registryProviderEvents = 0
$registryUnnamedData = 0
$registryFieldNames = [System.Collections.Generic.HashSet[string]]::new()
$failures = @{}
$keyHasher = [Security.Cryptography.HMACSHA256]::new([Security.Cryptography.RandomNumberGenerator]::GetBytes(32))
try {
  # Raw ETL and XML remain on the disposable runner. Only operation numbers,
  # NTSTATUS, hive class and a truncated hash of a key are reported publicly.
  # The ETL contains hundreds of thousands of unrelated runner events before
  # the worker starts. Filter by the exact recorded PIDs in the event reader,
  # before applying the output cap, so the cap cannot hide worker activity.
  $pidPredicate = (@($workerPids | ForEach-Object { '@ProcessID={0}' -f $_ }) -join ' or ')
  $xpath = "*[System[Execution[$pidPredicate]]]"
  Get-WinEvent -Path $TracePath -Oldest -FilterXPath $xpath -MaxEvents $limit -ErrorAction Stop | ForEach-Object {
    $eventsRead++
    if (-not $workerPids.Contains([int]$_.ProcessId)) { return }
    $xml = [xml]$_.ToXml()
    $fields = @{}
    $isRegistryProvider = [string]$_.ProviderName -match 'Registry'
    if ($isRegistryProvider) { $registryProviderEvents++ }
    foreach ($field in $xml.SelectNodes("//*[local-name()='Data']")) {
      $name = $field.GetAttribute('Name')
      if ($isRegistryProvider -and $name -match '^[A-Za-z][A-Za-z0-9_]{0,39}$') { [void]$registryFieldNames.Add($name) }
      if ($isRegistryProvider -and -not $name) { $registryUnnamedData++ }
      if ($name -and $field.InnerText) { $fields[$name] = $field.InnerText }
    }
    # Manifest registry OpenKey events can carry BaseName/RelativeName rather
    # than KeyName. Count their shape without disclosing any raw value.
    if (-not ($fields.ContainsKey('KeyName') -or $fields.ContainsKey('RelativeName') -or $fields.ContainsKey('BaseName'))) { return }
    $registryFieldEvents++
    if (-not $fields.ContainsKey('Status')) { return }
    $registryEvents++
    try {
      $raw = [string]$fields['Status']
      $status = if ($raw.StartsWith('0x', [StringComparison]::OrdinalIgnoreCase)) {
        [Convert]::ToUInt32($raw.Substring(2), 16)
      } else { [uint32]([int64]::Parse($raw) -band [int64]0xffffffff) }
    } catch { return }
    if (($status -band [uint32]3221225472) -ne [uint32]3221225472) { return }
    $key = if ($fields.ContainsKey('KeyName')) { [string]$fields['KeyName'] }
           else { [string]$fields['BaseName'] + [string]$fields['RelativeName'] }
    $scope = if ($key -match '^(?i)\\REGISTRY\\MACHINE\\') { 'HKLM' }
             elseif ($key -match '^(?i)\\REGISTRY\\USER\\') { 'HKCU' }
             else { 'other' }
    $digest = [Convert]::ToHexString($keyHasher.ComputeHash(
      [Text.Encoding]::UTF8.GetBytes($key.ToLowerInvariant()))).Substring(0, 12).ToLowerInvariant()
    $label = 'op={0} status=0x{1:x8} scope={2} key_tag={3}' -f $_.Opcode, $status, $scope, $digest
    $failures[$label] = 1 + [int]$failures[$label]
  }
} catch {
  Write-Host 'LPAC registry trace could not be decoded on this runner; no registry cause is inferred.'
  exit 0
}

Write-Host "LPAC registry trace: worker_pids=$($workerPids.Count) events_read=$eventsRead registry_provider_events=$registryProviderEvents unnamed_data_elements=$registryUnnamedData worker_registry_fields=$registryFieldEvents worker_registry_events=$registryEvents capped=$($eventsRead -ge $limit) candidate_failure_kinds=$($failures.Count)"
Write-Host "LPAC registry trace field names (no values): $((@($registryFieldNames | Sort-Object | Select-Object -First 20)) -join ',')"
$failures.GetEnumerator() | Sort-Object Value -Descending | Select-Object -First 30 | ForEach-Object {
  Write-Host ('LPAC registry denial candidate: {0} count={1}' -f $_.Key, $_.Value)
}
$keyHasher.Dispose()
Write-Host 'Registry denials may be harmless probes; a matching key hash alone does not identify the Python loader dependency.'
