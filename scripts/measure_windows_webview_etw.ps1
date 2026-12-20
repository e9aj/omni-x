# Hosted-only opt-in diagnostic. Raw traces remain on the disposable runner.
param([Parameter(Mandatory)][string]$AppPath)
$ErrorActionPreference = 'Stop'
if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or -not $env:RUNNER_TEMP -or
    -not $env:RUNNER_NAME -or -not $env:OMNIX_IPC_TOKEN) {
  throw 'A disposable hosted runner and synthetic IPC token are required'
}
. (Join-Path $PSScriptRoot 'windows_accessible_input.ps1')
Add-Type -AssemblyName UIAutomationClient
$root = Join-Path $env:RUNNER_TEMP ('omnix-webview-trace-' + [guid]::NewGuid().ToString('N'))
if (Test-Path -LiteralPath $root) { throw 'Trace directory already exists' }
[void][IO.Directory]::CreateDirectory($root)
$profile = Join-Path $root 'WebView2.wprp'
$trace = Join-Path $root 'startup.etl'
# MicrosoftEdge/WebView2Feedback, pinned to the reviewed revision and bytes.
$source = 'https://raw.githubusercontent.com/MicrosoftEdge/WebView2Feedback/8521755149801fc1b30d074b5fc467a492bd7971/diagnostics/resources/WebView2.wprp'
$expected = '1D0F1186E60DECBFF6B282A013E5304189E2A0B53015B6A91B0AD976FC994158'
$keys = @('TEMP','TMP','WEBVIEW2_USER_DATA_FOLDER','OMNIX_DATA_DIR','OMNIX_VAULT_DIR')
$previous = @{}
foreach ($key in $keys) { $previous[$key] = [Environment]::GetEnvironmentVariable($key, 'Process') }
$started = $false
$desktop = $null
try {
  Invoke-WebRequest -Uri $source -OutFile $profile -ErrorAction Stop
  if ((Get-FileHash -LiteralPath $profile -Algorithm SHA256).Hash -ne $expected) {
    throw 'Microsoft trace profile hash mismatch'
  }
  # Never stop a recording unless this script successfully started it.
  & wpr.exe -start $profile -filemode *> $null
  if ($LASTEXITCODE -ne 0) { throw 'Windows Performance Recorder could not start' }
  $started = $true
  $env:TEMP = $root; $env:TMP = $root
  $env:WEBVIEW2_USER_DATA_FOLDER = Join-Path $root 'webview'
  $env:OMNIX_DATA_DIR = Join-Path $root 'data'
  $env:OMNIX_VAULT_DIR = Join-Path $root 'vault'
  $launched = [DateTime]::UtcNow
  $watch = [Diagnostics.Stopwatch]::StartNew()
  $desktop = Start-Process -FilePath $AppPath -PassThru
  $ready = $false
  while ($watch.ElapsedMilliseconds -lt 90000) {
    if ($desktop.HasExited) { throw 'Traced desktop exited before input was available' }
    $desktop.Refresh()
    if ($desktop.MainWindowHandle -ne [IntPtr]::Zero -and $desktop.MainWindowTitle -eq 'OMNI-X') {
      $window = [System.Windows.Automation.AutomationElement]::FromHandle($desktop.MainWindowHandle)
      if ($window -and (Get-OmnixAccessibleInput -Window $window -Name 'Message OMNI-X')) {
        $ready = $true; break
      }
    }
    Start-Sleep -Milliseconds 100
  }
  $inputMs = $watch.ElapsedMilliseconds
  if (-not $ready) { throw 'Traced desktop did not expose accessible input within 90 seconds' }
  $processes = @(Get-CimInstance Win32_Process -Property ProcessId,ParentProcessId,Name)
  $owned = [Collections.Generic.HashSet[int]]::new()
  [void]$owned.Add($desktop.Id)
  do {
    $changed = $false
    foreach ($process in $processes) {
      if ($owned.Contains([int]$process.ParentProcessId) -and $owned.Add([int]$process.ProcessId)) { $changed = $true }
    }
  } while ($changed)
  & wpr.exe -stop $trace 'OMNI-X synthetic startup' *> $null
  if ($LASTEXITCODE -ne 0) { throw 'Windows Performance Recorder could not stop' }
  $started = $false
  $provider = [guid]'E16EC3D2-BB0F-4E8F-BDB8-DE0BEA82DC3D'
  $counts = @{}
  # Read event headers only. Never print messages, paths or payloads.
  Get-WinEvent -Path $trace -Oldest -ErrorAction Stop | ForEach-Object {
    if ($_.ProviderId -eq $provider -and $null -ne $_.ProcessId -and $owned.Contains([int]$_.ProcessId)) {
      $id = [int]$_.Id
      if (-not $counts.ContainsKey($id)) { $counts[$id] = @{ count = 0; first = $null; last = $null } }
      $counts[$id].count++
      if ($null -ne $_.TimeCreated) {
        $offset = [int]($_.TimeCreated.ToUniversalTime() - $launched).TotalMilliseconds
        if ($offset -ge 0 -and $offset -le 180000) {
          if ($null -eq $counts[$id].first -or $offset -lt $counts[$id].first) { $counts[$id].first = $offset }
          if ($null -eq $counts[$id].last -or $offset -gt $counts[$id].last) { $counts[$id].last = $offset }
        }
      }
    }
  }
  $total = 0
  foreach ($entry in $counts.Values) { $total += $entry.count }
  Write-Host "WebView ETW instrumented input_ms=$inputMs owned_processes=$($owned.Count) provider_events=$total"
  foreach ($id in @($counts.Keys | Sort-Object | Select-Object -First 30)) {
    Write-Host "WebView ETW event_id=$id count=$($counts[$id].count) first_ms=$($counts[$id].first) last_ms=$($counts[$id].last)"
  }
  if ($counts.Count -eq 0) { Write-Host 'WebView ETW provider headers unavailable for owned processes' }
} catch {
  # Errors from tracing tools can include private paths or event payloads.
  throw 'Hosted WebView trace could not be completed; no raw trace was published'
} finally {
  if ($started) {
    & wpr.exe -stop $trace 'OMNI-X synthetic startup cleanup' *> $null
    if ($LASTEXITCODE -ne 0) { Write-Warning 'Owned trace could not be stopped cleanly' }
  }
  if ($desktop) {
    if (-not $desktop.HasExited) {
      if ($desktop.MainWindowTitle -eq 'OMNI-X') {
        [void]$desktop.CloseMainWindow()
        [void]$desktop.WaitForExit(20000)
      }
      if (-not $desktop.HasExited) { $desktop.Kill($true); [void]$desktop.WaitForExit(5000) }
    }
    $desktop.Dispose()
  }
  foreach ($key in $keys) { [Environment]::SetEnvironmentVariable($key, $previous[$key], 'Process') }
  # Delete only the two known files in this freshly created hosted directory.
  foreach ($file in @($trace, $profile)) {
    if ([IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($file)) -ne [IO.Path]::GetFullPath($root)) {
      throw 'Trace cleanup path failed validation'
    }
    if ([IO.File]::Exists($file)) { [IO.File]::Delete($file) }
  }
}
