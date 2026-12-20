param(
  [Parameter(Mandatory)][string]$ControlPath,
  [switch]$CompareBuildThreads,
  [switch]$CompareBackendOverlap,
  [string]$BackendPath,
  [ValidateRange(1, 3)][int]$Round
)

# Diagnostic only. Never run against an owner profile or substitute this for
# the installed product's accessible-input acceptance probe.
if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or -not $env:RUNNER_TEMP) {
  throw 'The WebView control requires a disposable GitHub-hosted runner'
}
if (-not (Test-Path -LiteralPath $ControlPath -PathType Leaf)) { throw 'WebView control executable is missing' }
if ($CompareBackendOverlap -and ($env:GITHUB_ACTIONS -ne 'true' -or $CompareBuildThreads -or -not $BackendPath -or -not (Test-Path -LiteralPath $BackendPath -PathType Leaf))) {
  throw 'Backend overlap requires a packaged backend and cannot be combined with thread comparison'
}
if ($PSBoundParameters.ContainsKey('Round') -and ($CompareBackendOverlap -or $CompareBuildThreads)) {
  throw 'A single round cannot be combined with control experiments'
}
if ($CompareBackendOverlap -and ((Split-Path -Leaf $BackendPath) -ne 'omnix-backend.exe' -or
    -not (Test-Path -LiteralPath (Join-Path (Split-Path -Parent $BackendPath) '_internal/python313.dll') -PathType Leaf))) {
  throw 'Hosted packaged backend layout could not be verified'
}
Add-Type -AssemblyName UIAutomationClient
. (Join-Path $PSScriptRoot 'windows_webview_udf.ps1')
. (Join-Path $PSScriptRoot 'windows_accessible_input.ps1')
. (Join-Path $PSScriptRoot 'compare_windows_startup_control.ps1')
. (Join-Path $PSScriptRoot 'windows_startup_resources.ps1')
if (-not ('OmnixControlWindow' -as [type])) {
  Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
public static class OmnixControlWindow {
  public delegate bool Callback(IntPtr hwnd, IntPtr data);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hwnd);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint processId);
  [DllImport("user32.dll")] public static extern bool EnumWindows(Callback callback, IntPtr data);
  [DllImport("user32.dll")] public static extern bool PostMessageW(IntPtr hwnd, uint message, IntPtr w, IntPtr l);
  public static IntPtr[] VisibleWindows(int processId) {
    var result = new List<IntPtr>();
    EnumWindows(delegate(IntPtr hwnd, IntPtr data) {
      uint owner;
      GetWindowThreadProcessId(hwnd, out owner);
      if (owner != (uint)processId || !IsWindowVisible(hwnd)) return true;
      result.Add(hwnd);
      return result.Count < 33;
    }, IntPtr.Zero);
    if (result.Count > 32) throw new InvalidOperationException("Too many control windows");
    return result.ToArray();
  }
  public static bool Close(IntPtr hwnd, int processId) {
    uint owner;
    GetWindowThreadProcessId(hwnd, out owner);
    return hwnd != IntPtr.Zero && owner == (uint)processId && IsWindowVisible(hwnd)
      && PostMessageW(hwnd, 0x0010, IntPtr.Zero, IntPtr.Zero);
  }
}
'@
}
$root = Join-Path $env:RUNNER_TEMP ('omnix-webview-control-' + [guid]::NewGuid().ToString('N'))
if (Test-Path -LiteralPath $root) { throw 'Control fixture already exists' }
[void][IO.Directory]::CreateDirectory($root)
$previousUdf = $env:WEBVIEW2_USER_DATA_FOLDER
$process = $null
$controlWindow = [IntPtr]::Zero
$handles = @()
$results = @()
$backend = $null
$backendHeaders = $null
$backendUri = $null
$backendLaunchLead = $null
try {
  $rounds = if ($PSBoundParameters.ContainsKey('Round')) { @($Round) } else { @(1..3) }
  foreach ($round in $rounds) {
    $modes = if ($CompareBackendOverlap) {
      if ($round % 2) { @('idle', 'overlap') } else { @('overlap', 'idle') }
    } elseif (-not $CompareBuildThreads) { @('standard') } elseif ($round % 2) { @('inline', 'background') } else { @('background', 'inline') }
    foreach ($mode in $modes) {
    $udf = Join-Path $root "round-$round-$mode-webview"
    $env:WEBVIEW2_USER_DATA_FOLDER = $udf
    $labels = if ($CompareBackendOverlap) { @('first-process-fresh-udf') } else { @('first-process-fresh-udf', 'second-process-same-udf') }
    foreach ($label in $labels) {
      if ($label -eq 'first-process-fresh-udf' -and (Test-Path -LiteralPath $udf)) {
        throw 'Control WebView directory was not fresh'
      }
      $output = Join-Path $root "round-$round-$mode-$label.txt"
      if ($CompareBackendOverlap -and $mode -eq 'overlap') {
        # Start immediately before the control to avoid delaying its input
        # probe with process-launch work. No provider requests are made.
        $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
        try { $listener.Start(); $port = $listener.LocalEndpoint.Port } finally { $listener.Stop() }
        $fixture = Join-Path $root "backend-$round"
        [void][IO.Directory]::CreateDirectory($fixture)
        $token = [guid]::NewGuid().ToString('N')
        $backendHeaders = @{ Authorization = "Bearer $token"; Origin = 'tauri://localhost' }
        $backendUri = "http://127.0.0.1:$port"
        $backendLaunched = [Diagnostics.Stopwatch]::StartNew()
        $backend = Start-Process -FilePath $BackendPath -ArgumentList '--port', "$port" -WorkingDirectory $fixture `
          -Environment @{ OMNIX_IPC_TOKEN = $token; OMNIX_DATA_DIR = $fixture; OMNIX_VAULT_DIR = (Join-Path $fixture 'Brain') } `
          -RedirectStandardOutput (Join-Path $fixture 'stdout.txt') -RedirectStandardError (Join-Path $fixture 'stderr.txt') -PassThru
        [void]$backend.Handle
      }
      $timer = [Diagnostics.Stopwatch]::StartNew()
      if ($backend) { $backendLaunchLead = $backendLaunched.ElapsedMilliseconds }
      $process = if ($CompareBuildThreads) {
        Start-Process -FilePath $ControlPath -ArgumentList "--compare-build-$mode" -RedirectStandardOutput $output -PassThru
      } else { Start-Process -FilePath $ControlPath -RedirectStandardOutput $output -PassThru }
      $inputMs = $null
      $sawWindow = $false
      $sawAutomation = $false
      $sawEdit = $false
      $inputDiagnostic = 'unavailable'
      $controlWindow = [IntPtr]::Zero
      while ($timer.ElapsedMilliseconds -lt 90000) {
        if ($process.HasExited) { throw 'Control exited before exposing its input' }
        $windows = @([OmnixControlWindow]::VisibleWindows($process.Id))
        if ($windows.Count) { $sawWindow = $true }
        $readyWindows = @()
        foreach ($hwnd in $windows) {
          try {
            $window = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
            if (-not $window) { continue }
            $sawAutomation = $true
            $input = Get-OmnixAccessibleInput -Window $window -Name 'WebView control input'
            if ($input) { $sawEdit = $true; $readyWindows += $hwnd }
          } catch [System.Windows.Automation.ElementNotAvailableException] { }
        }
        # Native captions are not an accessibility readiness signal. Require
        # the exact enabled, focusable input in one visible owned window.
        if ($readyWindows.Count -gt 1) { throw 'Control input appeared in multiple owned windows' }
        if ($readyWindows.Count -eq 1) {
          $controlWindow = $readyWindows[0]
          $inputMs = $timer.ElapsedMilliseconds
          break
        }
        Start-Sleep -Milliseconds 100
      }
      if ($null -eq $inputMs) {
        foreach ($hwnd in @([OmnixControlWindow]::VisibleWindows($process.Id))) {
          try {
            $window = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
            if ($window) { $inputDiagnostic = Get-OmnixAccessibleInputDiagnostic -Window $window -Name 'WebView control input' }
          } catch [System.Windows.Automation.ElementNotAvailableException] { }
        }
        $builderRecorded = (Test-Path -LiteralPath $output) -and [bool](Select-String -LiteralPath $output -Pattern '^control_builder_start_ms=' -Quiet)
        $pageStarted = (Test-Path -LiteralPath $output) -and [bool](Select-String -LiteralPath $output -Pattern '^control_page_started=true$' -Quiet)
        $pageFinished = (Test-Path -LiteralPath $output) -and [bool](Select-String -LiteralPath $output -Pattern '^control_page_finished=true$' -Quiet)
        $domReady = (Test-Path -LiteralPath $output) -and [bool](Select-String -LiteralPath $output -Pattern '^control_dom_ready=true$' -Quiet)
        throw "Control input unavailable within 90 seconds; visible=$sawWindow automation=$sawAutomation exact_input=$sawEdit builder_recorded=$builderRecorded page_started=$pageStarted page_finished=$pageFinished dom_ready=$domReady $inputDiagnostic"
      }
      if ($backend) {
        # Require the exact launched process to authenticate successfully.
        # This check occurs after the input timing has been recorded.
        $health = $null
        $deadline = [DateTime]::UtcNow.AddSeconds(30)
        do {
          if ($backend.HasExited) { throw 'Hosted backend exited before health verification' }
          try { $health = Invoke-RestMethod -Uri "$backendUri/v1/health" -Headers $backendHeaders -TimeoutSec 1 } catch { }
          if (-not $health) { Start-Sleep -Milliseconds 100 }
        } while (-not $health -and [DateTime]::UtcNow -lt $deadline)
        if (-not $health -or $health.status -ne 'ok' -or [int]$health.pid -ne $backend.Id) {
          throw 'Hosted backend identity could not be verified'
        }
        $stopped = Invoke-RestMethod -Uri "$backendUri/v1/shutdown" -Method Post -Headers $backendHeaders -Body '{}' -ContentType 'application/json' -TimeoutSec 5
        if (-not $stopped.stopping -or -not $backend.WaitForExit(20000) -or $backend.ExitCode -ne 0) {
          throw 'Hosted backend did not shut down cleanly'
        }
        $backend.Dispose(); $backend = $null; $backendHeaders = $null; $backendUri = $null
      }
      # Verify the owned WebView uses the synthetic directory after the probe.
      $processes = @(Get-CimInstance Win32_Process -Property ProcessId,ParentProcessId,Name)
      $owned = [Collections.Generic.HashSet[int]]::new()
      [void]$owned.Add($process.Id)
      do {
        $changed = $false
        foreach ($entry in $processes) {
          if ($owned.Contains([int]$entry.ParentProcessId) -and $owned.Add([int]$entry.ProcessId)) { $changed = $true }
        }
      } while ($changed)
      $browser = @($processes | Where-Object { $owned.Contains([int]$_.ProcessId) -and $_.Name -eq 'msedgewebview2.exe' } | Where-Object {
        $id = [int]$_.ProcessId
        $detail = Get-CimInstance Win32_Process -Filter "ProcessId = $id" -Property CommandLine
        if (-not $detail) { return $false }
        Test-OmnixWebViewUserDataDirectory $detail.CommandLine $udf
      })
      if ($browser.Count -eq 0) { throw 'Control WebView data directory could not be verified' }
      foreach ($entry in $processes | Where-Object { $owned.Contains([int]$_.ProcessId) -and $_.Name -eq 'msedgewebview2.exe' }) {
        try {
          $handle = [Diagnostics.Process]::GetProcessById([int]$entry.ProcessId)
          [void]$handle.Handle
          $handles += $handle
        } catch [ArgumentException] { }
      }
      $lines = @(Get-Content -LiteralPath $output)
      $markers = @($lines | Where-Object { $_ -match '^control_builder_start_ms=(\d+) control_builder_duration_ms=(\d+)$' })
      $marker = if ($markers.Count -eq 1) { [regex]::Match($markers[0], '^control_builder_start_ms=(\d+) control_builder_duration_ms=(\d+)$') } else { $null }
      if (-not $marker -or -not $marker.Success) {
        throw 'Control builder timing marker is missing or invalid'
      }
      $phase = if (-not $CompareBuildThreads) { Read-OmnixWebViewPhaseMarker -Lines $lines -BuilderMs ([long]$marker.Groups[2].Value) } else { $null }
      $resources = $null
      $sampleWindow = $null
      if (-not $CompareBuildThreads -and -not $CompareBackendOverlap) {
        # Sample only after the unchanged accessible-input probe and profile
        # verification. Do not include this work in the readiness measurement.
        $resourceProcesses = @($processes | Where-Object {
          $owned.Contains([int]$_.ProcessId) -and ($_.ProcessId -eq $process.Id -or $_.Name -eq 'msedgewebview2.exe')
        } | ForEach-Object {
          $role = if ($_.ProcessId -eq $process.Id) { 'desktop' } else { 'webview' }
          [pscustomobject]@{ id = [int]$_.ProcessId; name = [string]$_.Name; role = $role }
        })
        $sampleStart = $timer.ElapsedMilliseconds
        $resources = Get-OmnixStartupResourceObservation $resourceProcesses $process.StartTime
        $sampleWindow = Get-OmnixStartupSampleWindow $inputMs $sampleStart $timer.ElapsedMilliseconds
      }
      $results += [pscustomobject]@{ round = $round; mode = $mode; label = $label; input = $inputMs; start = $marker.Groups[1].Value; builder = $marker.Groups[2].Value; environment = $phase.environment_ms; post_environment = $phase.post_environment_builder_ms; backend_launch_lead = $backendLaunchLead; resources = $resources; sample_window = $sampleWindow }
      $backendLaunchLead = $null
      if (-not [OmnixControlWindow]::Close($controlWindow, $process.Id) -or -not $process.WaitForExit(20000)) {
        throw 'Control window did not close gracefully'
      }
      if ($process.ExitCode -ne 0) { throw 'Control exited unsuccessfully' }
      foreach ($handle in $handles) {
        if (-not $handle.WaitForExit(15000)) { throw 'Control WebView did not stop after close' }
        $handle.Dispose()
      }
      $handles = @()
      $process.Dispose()
      $process = $null
    }
    }
  }
  if ($PSBoundParameters.ContainsKey('Round')) {
    $results | Select-Object round, label, input, builder
    return
  }
  if ($CompareBackendOverlap) {
    foreach ($sample in $results) {
      Write-Host "Hosted backend overlap: round=$($sample.round); mode=$($sample.mode); input_ms=$($sample.input); builder_ms=$($sample.builder); environment_ms=$($sample.environment); post_environment_ms=$($sample.post_environment); backend_launch_lead_ms=$($sample.backend_launch_lead)"
    }
    foreach ($comparison in (Get-OmnixBackendOverlapComparison -Samples $results)) {
      Write-Host "Hosted backend overlap medians: idle_input_ms=$($comparison.idle_input); overlap_input_ms=$($comparison.overlap_input); input_delta_ms=$($comparison.input_delta); idle_builder_ms=$($comparison.idle_builder); overlap_builder_ms=$($comparison.overlap_builder)"
    }
    Write-Host 'Same static control and exact accessible-input probe, alternating order with fresh WebView profiles. The packaged backend starts just before the control process; launch lead is reported. OS caches, antivirus and runner load remain uncontrolled. This does not measure product acceptance.'
    return
  }
  if ($CompareBuildThreads) {
    foreach ($sample in $results) {
      Write-Host "Hosted WebView thread comparison: round=$($sample.round); mode=$($sample.mode); $($sample.label); input_ms=$($sample.input); builder_ms=$($sample.builder)"
    }
    foreach ($comparison in (Get-OmnixWebViewThreadComparison -Samples $results)) {
      Write-Host "Hosted WebView thread medians: $($comparison.label); inline_input_ms=$($comparison.inline); background_input_ms=$($comparison.background); delta_ms=$($comparison.delta)"
    }
    Write-Host 'Both modes use the same static page and builder. Runs alternate order; OS caches and runner load are uncontrolled. This does not establish product cold-input acceptance.'
    return
  }
  foreach ($sample in $results) {
    Write-Host "Hosted minimal WebView control: round=$($sample.round); $($sample.label); control_input_ms=$($sample.input); builder_start_ms=$($sample.start); builder_duration_ms=$($sample.builder); environment_ms=$($sample.environment); post_environment_builder_ms=$($sample.post_environment)"
    foreach ($role in @('desktop', 'webview')) {
      $observation = $sample.resources[$role]
      Write-Host "Hosted control resources: round=$($sample.round); sample=$($sample.label); role=$role; count=$($observation.count); complete=$($observation.complete); cpu_ms=$($observation.cpu_ms); process_elapsed_sum_ms=$($observation.process_elapsed_sum_ms); sample_after_input_ms=$($sample.sample_window.after_input_ms); sample_duration_ms=$($sample.sample_window.duration_ms)"
    }
  }
  Write-Host 'Resource CPU and process lifetimes are cumulative post-input samples. Parallel CPU can exceed elapsed time. These values do not measure builder-interval CPU or establish a cause for delays.'
  if ($env:OMNIX_STARTUP_PRODUCT_SAMPLES) {
    if ($env:OMNIX_STARTUP_PRODUCT_SAMPLES.Length -gt 4000) { throw 'Product startup sample summary exceeds its bound' }
    $product = @(ConvertFrom-Json -InputObject $env:OMNIX_STARTUP_PRODUCT_SAMPLES)
    foreach ($comparison in Get-OmnixStartupComparison -Product $product -Control $results) {
      $builderDelta = if ($null -eq $comparison.builder_delta_ms) { 'unavailable' } else { $comparison.builder_delta_ms }
      Write-Host "Hosted WebView comparison medians: $($comparison.sample); product_input_ms=$($comparison.product_input_ms); control_input_ms=$($comparison.control_input_ms); input_delta_ms=$($comparison.input_delta_ms); product_builder_ms=$($comparison.product_builder_ms); control_builder_ms=$($comparison.control_builder_ms); builder_delta_ms=$builderDelta"
    }
    Write-Host 'Deltas are product minus control medians from separate runs on the same runner. They do not isolate a causal content cost or reset OS caches.'
  } else {
    Write-Host 'Hosted WebView comparison unavailable: the product probe did not publish a complete sample set.'
  }
  Write-Host 'Control uses a separate minimal Tauri executable and static input, without product backend, React or plugins. These timings are not product accessible-input acceptance. Fresh data directories do not clear OS caches; runner load and antivirus remain uncontrolled.'
} finally {
  try {
    if ($process -and -not $process.HasExited) {
      if ($controlWindow -ne [IntPtr]::Zero -and [OmnixControlWindow]::Close($controlWindow, $process.Id)) { [void]$process.WaitForExit(20000) }
      if (-not $process.HasExited) { $process.Kill($true); [void]$process.WaitForExit(5000) }
    }
  } finally {
    if ($backend) {
      try {
        if (-not $backend.HasExited -and $backendUri -and $backendHeaders) {
          try {
            $health = Invoke-RestMethod -Uri "$backendUri/v1/health" -Headers $backendHeaders -TimeoutSec 1
            if ([int]$health.pid -eq $backend.Id) {
              [void](Invoke-RestMethod -Uri "$backendUri/v1/shutdown" -Method Post -Headers $backendHeaders -Body '{}' -ContentType 'application/json' -TimeoutSec 2)
              [void]$backend.WaitForExit(5000)
            }
          } catch { }
        }
        if (-not $backend.HasExited) { $backend.Kill($true); [void]$backend.WaitForExit(5000) }
      } finally { $backend.Dispose() }
    }
    foreach ($handle in $handles) { $handle.Dispose() }
    if ($process) { $process.Dispose() }
    $env:WEBVIEW2_USER_DATA_FOLDER = $previousUdf
  }
}
