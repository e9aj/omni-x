# Hosted-only opt-in diagnostic. Raw traces remain on the disposable runner.
param([Parameter(Mandatory)][string]$AppPath)
$ErrorActionPreference = 'Stop'
if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or -not $env:RUNNER_TEMP -or
    -not $env:RUNNER_NAME -or -not $env:OMNIX_IPC_TOKEN) {
  throw 'A disposable hosted runner and synthetic IPC token are required'
}
. (Join-Path $PSScriptRoot 'windows_accessible_input.ps1')
. (Join-Path $PSScriptRoot 'windows_webview_native_markers.ps1')
Add-Type -AssemblyName UIAutomationClient
$root = Join-Path $env:RUNNER_TEMP ('omnix-webview-trace-' + [guid]::NewGuid().ToString('N'))
if (Test-Path -LiteralPath $root) { throw 'Trace directory already exists' }
[void][IO.Directory]::CreateDirectory($root)
$profile = Join-Path $root 'WebView2.wprp'
$trace = Join-Path $root 'startup.etl'
$pidFile = Join-Path $root 'owned-pids.txt'
$supervisorLog = Join-Path $root 'omnix-desktop-supervisor.log'
$traceProject = Join-Path $PSScriptRoot 'lpac_trace_probe/LpacTraceProbe.csproj'
# MicrosoftEdge/WebView2Feedback, pinned to the reviewed revision and bytes.
$source = 'https://raw.githubusercontent.com/MicrosoftEdge/WebView2Feedback/8521755149801fc1b30d074b5fc467a492bd7971/diagnostics/resources/WebView2.wprp'
$expected = '1D0F1186E60DECBFF6B282A013E5304189E2A0B53015B6A91B0AD976FC994158'
$keys = @('TEMP','TMP','WEBVIEW2_USER_DATA_FOLDER','OMNIX_DATA_DIR','OMNIX_VAULT_DIR')
$previous = @{}
foreach ($key in $keys) { $previous[$key] = [Environment]::GetEnvironmentVariable($key, 'Process') }
$started = $false
$desktop = $null
try {
  & dotnet build $traceProject --configuration Release --nologo --verbosity quiet *> $null
  if ($LASTEXITCODE -ne 0) { throw 'Trace decoder could not be built' }
  & dotnet run --project $traceProject --configuration Release --no-build -- --webview --self-test *> $null
  if ($LASTEXITCODE -ne 0) { throw 'Trace decoder self-test failed' }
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
  # TraceLogging uses event ID zero for many events. Decode names into a fixed
  # category allowlist without publishing names, payloads, paths or process IDs.
  [IO.File]::WriteAllLines($pidFile, [string[]]@($owned | ForEach-Object { $_.ToString() }))
  $launchedMs = ([DateTimeOffset]$launched).ToUnixTimeMilliseconds().ToString([Globalization.CultureInfo]::InvariantCulture)
  Write-Host "WebView ETW instrumented input_ms=$inputMs owned_processes=$($owned.Count)"
  # Read the same launch's native log only after the trace and input timer stop.
  # Its process-relative clock is distinct from ETW's launch-relative clock.
  $native = Get-OmnixTracedNativeMarkers -LogPath $supervisorLog -ProcessId $desktop.Id
  Write-Host (Format-OmnixTracedNativeMarkers -Markers $native)
  Write-Host 'WebView ETW native markers are from the traced process; native and ETW offsets use distinct clocks. Ordinary startup samples remain separate.'
  $summary = @(& dotnet run --project $traceProject --configuration Release --no-build -- --webview $trace $pidFile $launchedMs 2>$null)
  if ($LASTEXITCODE -ne 0) { throw 'Trace category decoding failed' }
  foreach ($line in $summary) {
    if ($line -match '^WebView ETW category=(environment|controller|navigation|renderer|gpu|browser|other) count=\d+ first_ms=\d+ last_ms=\d+$' -or
        $line -match '^WebView ETW image=(webview-loader|webview-process|edge-runtime|desktop) count=\d+ first_ms=\d+ last_ms=\d+$' -or
        $line -ceq 'WebView ETW image categories unavailable' -or
        $line -ceq 'WebView ETW named event categories unavailable') { Write-Host $line }
  }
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
  # Delete only the known files in this freshly created hosted directory.
  foreach ($file in @($trace, $profile, $pidFile, $supervisorLog)) {
    if ([IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($file)) -ne [IO.Path]::GetFullPath($root)) {
      throw 'Trace cleanup path failed validation'
    }
    if ([IO.File]::Exists($file)) { [IO.File]::Delete($file) }
  }
}
