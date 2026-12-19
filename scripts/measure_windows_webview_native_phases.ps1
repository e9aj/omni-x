param([Parameter(Mandatory)][string]$ControlPath)

# Hosted diagnostic only. This control has no page or accessible-input probe.
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or -not $env:RUNNER_TEMP) {
  throw 'A disposable GitHub-hosted runner is required'
}
if (-not (Test-Path -LiteralPath $ControlPath -PathType Leaf)) { throw 'Native WebView control is missing' }
. (Join-Path $PSScriptRoot 'windows_webview_native_phases.ps1')
. (Join-Path $PSScriptRoot 'windows_webview_udf.ps1')
function Wait-OmnixNativeWebViewExit {
  param([string[]]$Directories)
  $deadline = [DateTime]::UtcNow.AddSeconds(15)
  do {
    $live = @(Get-CimInstance Win32_Process -Filter "Name = 'msedgewebview2.exe'" -Property CommandLine | Where-Object {
      $command = $_.CommandLine
      @($Directories | Where-Object { Test-OmnixWebViewUserDataDirectory $command $_ }).Count -gt 0
    })
    if ($live.Count) { Start-Sleep -Milliseconds 250 }
  } while ($live.Count -and [DateTime]::UtcNow -lt $deadline)
  if ($live.Count) { throw 'Native WebView control still owns a data directory' }
}
$temp = (Resolve-Path -LiteralPath $env:RUNNER_TEMP).Path
$root = Join-Path $temp ('omnix-webview-phase-' + [guid]::NewGuid().ToString('N'))
if (Test-Path -LiteralPath $root) { throw 'Control directory already exists' }
[void][IO.Directory]::CreateDirectory($root)
$previousUdf = $env:WEBVIEW2_USER_DATA_FOLDER
$previousGate = $env:OMNIX_WEBVIEW_PHASE_CONTROL
$process = $null
$samples = @()
$udfs = @()
try {
  $env:OMNIX_WEBVIEW_PHASE_CONTROL = '1'
  foreach ($round in 1..3) {
    $udf = Join-Path $root "udf-$round"
    if (Test-Path -LiteralPath $udf) { throw 'Control data directory was not fresh' }
    $udfs += $udf
    $env:WEBVIEW2_USER_DATA_FOLDER = $udf
    foreach ($label in @('fresh-data-process', 'same-data-new-process')) {
      $output = Join-Path $root "round-$round-$label.out"
      $errors = Join-Path $root "round-$round-$label.err"
      $wall = [Diagnostics.Stopwatch]::StartNew()
      $process = Start-Process -FilePath $ControlPath -RedirectStandardOutput $output -RedirectStandardError $errors -PassThru
      if (-not $process.WaitForExit(90000)) {
        $process.Kill($true)
        [void]$process.WaitForExit(5000)
        throw 'Native WebView control timed out'
      }
      $wall.Stop()
      if ($process.ExitCode -ne 0) { throw 'Native WebView control failed' }
      $phase = Read-OmnixNativeWebViewPhase -Lines @(Get-Content -LiteralPath $output)
      $samples += [pscustomobject]@{ round = $round; label = $label; phase = $phase; wall = $wall.ElapsedMilliseconds }
      $process.Dispose()
      $process = $null
      Wait-OmnixNativeWebViewExit -Directories @($udf)
    }
  }
  foreach ($sample in $samples) {
    $phase = $sample.phase
    Write-Host "Hosted native WebView control: round=$($sample.round); $($sample.label); prepare_ms=$($phase.prepare); environment_ms=$($phase.environment); window_ms=$($phase.window); controller_ms=$($phase.controller); total_ms=$($phase.total); process_wall_ms=$($sample.wall)"
  }
  foreach ($label in @('fresh-data-process', 'same-data-new-process')) {
    $group = @($samples | Where-Object label -eq $label)
    if ($group.Count -ne 3) { throw 'Native WebView sample set is incomplete' }
    $environment = @($group | ForEach-Object { $_.phase.environment } | Sort-Object)[1]
    $controller = @($group | ForEach-Object { $_.phase.controller } | Sort-Object)[1]
    Write-Host "Hosted native WebView phase medians: $label; environment_ms=$environment; controller_ms=$controller"
  }
  Write-Host 'This hidden native control has no page or input. Fresh data is not an OS-cold reset. Timings cannot establish product accessible-input readiness.'
} finally {
  try {
    if ($process) {
      if (-not $process.HasExited) { $process.Kill($true); [void]$process.WaitForExit(5000) }
      $process.Dispose()
    }
    # A WebView may outlive its controller briefly. Never delete a live profile.
    Wait-OmnixNativeWebViewExit -Directories $udfs
    $resolved = (Resolve-Path -LiteralPath $root).Path
    if ($resolved -ne $root -or [IO.Path]::GetDirectoryName($resolved) -ne $temp -or
        [IO.Path]::GetFileName($resolved) -notmatch '^omnix-webview-phase-[0-9a-f]{32}$') {
      throw 'Native WebView cleanup path could not be verified'
    }
    $entries = @((Get-Item -LiteralPath $root -Force)) + @(Get-ChildItem -LiteralPath $root -Force -Recurse)
    if ($entries | Where-Object { $_.Attributes -band [IO.FileAttributes]::ReparsePoint }) {
      throw 'Native WebView cleanup encountered a redirected path'
    }
    [IO.Directory]::Delete($resolved, $true)
  } finally {
    $env:WEBVIEW2_USER_DATA_FOLDER = $previousUdf
    $env:OMNIX_WEBVIEW_PHASE_CONTROL = $previousGate
  }
}
