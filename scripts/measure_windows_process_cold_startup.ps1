param(
  [Parameter(Mandatory)][string]$AppPath,
  [Parameter(Mandatory)][string]$SupervisorLog,
  [ValidateRange(1, 3)][int]$Round
)

# Run only after normal acceptance in the disposable hosted runner.
if ($env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or -not $env:RUNNER_TEMP -or -not $env:RUNNER_NAME -or -not $env:OMNIX_IPC_TOKEN) {
  throw 'Process-cold measurement requires the hosted runner and its synthetic IPC token'
}
if (-not ('OmnixInputWindow' -as [type])) {
  # Match the acceptance helper's exact PID, visible HWND and title checks.
  Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class OmnixInputWindow {
  public delegate bool EnumWindowsProc(IntPtr hwnd, IntPtr lParam);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hwnd);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint processId);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr hwnd, StringBuilder text, int maxCount);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc callback, IntPtr lParam);
  [DllImport("user32.dll", SetLastError = true)] public static extern bool PostMessageW(IntPtr hwnd, uint message, IntPtr wParam, IntPtr lParam);
  public static IntPtr FindVisibleProcessWindow(int processId, string expectedTitle) {
    IntPtr found = IntPtr.Zero;
    EnumWindows(delegate(IntPtr hwnd, IntPtr lParam) {
      if (!IsWindowVisible(hwnd)) return true;
      uint owner;
      GetWindowThreadProcessId(hwnd, out owner);
      if (owner != (uint)processId) return true;
      var title = new StringBuilder(512);
      GetWindowText(hwnd, title, title.Capacity);
      if (!String.Equals(title.ToString(), expectedTitle, StringComparison.Ordinal)) return true;
      found = hwnd;
      return false;
    }, IntPtr.Zero);
    return found;
  }
  public static bool RequestExactClose(int processId, string expectedTitle) {
    IntPtr hwnd = FindVisibleProcessWindow(processId, expectedTitle);
    if (hwnd == IntPtr.Zero) return false;
    uint owner;
    GetWindowThreadProcessId(hwnd, out owner);
    return owner == (uint)processId && IsWindowVisible(hwnd) && PostMessageW(hwnd, 0x0010, IntPtr.Zero, IntPtr.Zero);
  }
}
'@
}
Add-Type -AssemblyName UIAutomationClient
. (Join-Path $PSScriptRoot 'windows_webview_udf.ps1')
. (Join-Path $PSScriptRoot 'windows_accessible_input.ps1')
. (Join-Path $PSScriptRoot 'windows_startup_resources.ps1')
$root = Join-Path $env:RUNNER_TEMP ('omnix-startup-fixture-' + [guid]::NewGuid().ToString('N'))
if (Test-Path -LiteralPath $root) { throw 'Synthetic startup fixture already exists' }
[void][IO.Directory]::CreateDirectory($root)
$previousUdf = $env:WEBVIEW2_USER_DATA_FOLDER
$previousData = $env:OMNIX_DATA_DIR
$previousVault = $env:OMNIX_VAULT_DIR
$results = @()
$desktop = $null
$handles = @()

try {
  # Microsoft documents this process environment variable as an override of
  # the WebView2 userDataFolder argument. No registry or host setting changes.
  # Three independent pairs, fixed in advance. No sample is retried or
  # discarded because of its duration.
  $rounds = if ($PSBoundParameters.ContainsKey('Round')) { @($Round) } else { @(1..3) }
  foreach ($round in $rounds) {
    $roundRoot = Join-Path $root "round-$round"
    [void][IO.Directory]::CreateDirectory($roundRoot)
    $udf = Join-Path $roundRoot 'webview'
    $env:WEBVIEW2_USER_DATA_FOLDER = $udf
    $env:OMNIX_DATA_DIR = Join-Path $roundRoot 'data'
    $env:OMNIX_VAULT_DIR = Join-Path $roundRoot 'vault'
    foreach ($label in @('first-process-fresh-udf', 'second-process-same-udf')) {
      if ($label -eq 'first-process-fresh-udf' -and (Test-Path -LiteralPath $udf)) {
        throw 'Fresh WebView data directory already exists'
      }
      $timer = [Diagnostics.Stopwatch]::StartNew()
      $desktop = Start-Process -FilePath $AppPath -PassThru
      $inputMs = $null
      while ($timer.ElapsedMilliseconds -lt 90000) {
        if ($desktop.HasExited) { throw 'Startup fixture exited before accessible input' }
        $hwnd = [OmnixInputWindow]::FindVisibleProcessWindow($desktop.Id, 'OMNI-X')
        if ($hwnd -ne [IntPtr]::Zero) {
          $window = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
          if ($window) {
            $input = Get-OmnixAccessibleInput -Window $window -Name 'Message OMNI-X'
            if ($input) { $inputMs = $timer.ElapsedMilliseconds; break }
          }
        }
        Start-Sleep -Milliseconds 100
      }
      if ($null -eq $inputMs) { throw 'Startup fixture did not expose enabled chat input within 90 seconds' }

      # Verify the override on an owned browser after measuring input. Never log
      # command lines or paths. Hold process handles to distinguish PID reuse.
      $processes = @(Get-CimInstance Win32_Process -Property ProcessId,ParentProcessId,Name)
      $owned = [Collections.Generic.HashSet[int]]::new()
      [void]$owned.Add($desktop.Id)
      do {
        $changed = $false
        foreach ($process in $processes) {
          if ($owned.Contains([int]$process.ParentProcessId) -and $owned.Add([int]$process.ProcessId)) { $changed = $true }
        }
      } while ($changed)
      $browser = @($processes | Where-Object {
        $owned.Contains([int]$_.ProcessId) -and $_.Name -eq 'msedgewebview2.exe'
      } | Where-Object {
        # Read command lines only for the owned WebView processes.
        $id = [int]$_.ProcessId
        $detail = Get-CimInstance Win32_Process -Filter "ProcessId = $id" -Property CommandLine
        if (-not $detail) { return $false }
        Test-OmnixWebViewUserDataDirectory $detail.CommandLine $udf
      })
      if ($browser.Count -eq 0) { throw 'Could not verify the owned WebView uses the synthetic data directory' }
      $handles = @()
      foreach ($process in $processes | Where-Object { $owned.Contains([int]$_.ProcessId) -and $_.Name -eq 'msedgewebview2.exe' }) {
        try {
          $handle = [Diagnostics.Process]::GetProcessById([int]$process.ProcessId)
          [void]$handle.Handle
          $handles += $handle
        } catch [ArgumentException] { }
      }
      $pidValue = $desktop.Id
      $builderMs = 'unavailable'
      if (Test-Path -LiteralPath $SupervisorLog) {
        $lines = @(Select-String -LiteralPath $SupervisorLog -Pattern "^pid=$pidValue window build (started|completed hidden) elapsed_ms=(\d+)$")
        $starts = @($lines | Where-Object { $_.Line -match 'window build started elapsed_ms=(\d+)$' })
        $ends = @($lines | Where-Object { $_.Line -match 'window build completed hidden elapsed_ms=(\d+)$' })
        if ($starts.Count -eq 1 -and $ends.Count -eq 1) {
          $start = [long]([regex]::Match($starts[0].Line, '(\d+)$').Groups[1].Value)
          $end = [long]([regex]::Match($ends[0].Line, '(\d+)$').Groups[1].Value)
          if ($end -ge $start) { $builderMs = $end - $start }
        }
      }
      # Observe only after the accessible-input timer has stopped. These are
      # cumulative CPU and instantaneous working-set sums for owned processes.
      $resourceProcesses = @($processes | Where-Object {
        $owned.Contains([int]$_.ProcessId) -and ($_.ProcessId -eq $desktop.Id -or
          $_.Name -ieq 'msedgewebview2.exe' -or $_.Name -match '^omnix-backend(?:-x86_64-pc-windows-msvc)?\.exe$')
      } | ForEach-Object {
        $role = if ($_.ProcessId -eq $desktop.Id) { 'desktop' } elseif ($_.Name -ieq 'msedgewebview2.exe') { 'webview' } else { 'backend' }
        [pscustomobject]@{ id = [int]$_.ProcessId; name = [string]$_.Name; role = $role }
      })
      $sampleStart = $timer.ElapsedMilliseconds
      $resources = Get-OmnixStartupResourceObservation $resourceProcesses $desktop.StartTime
      $sampleWindow = Get-OmnixStartupSampleWindow $inputMs $sampleStart $timer.ElapsedMilliseconds
      $results += [pscustomobject]@{ round = $round; sample = $label; input_ms = $inputMs; hidden_builder_ms = $builderMs; resources = $resources; sample_window = $sampleWindow }
      if (-not [OmnixInputWindow]::RequestExactClose($desktop.Id, 'OMNI-X')) { throw 'Startup fixture could not close its exact window' }
      if (-not $desktop.WaitForExit(20000)) { throw 'Startup fixture desktop did not close gracefully' }
      foreach ($handle in $handles) {
        if (-not $handle.WaitForExit(15000)) { throw 'Startup fixture WebView remained active after close' }
      }
      foreach ($handle in $handles) { $handle.Dispose() }
      $handles = @()
      $desktop.Dispose()
      $desktop = $null
    }
  }
  foreach ($result in $results) {
    Write-Host "Hosted startup sample: round=$($result.round); $($result.sample); accessible_input_ms=$($result.input_ms); hidden_builder_ms=$($result.hidden_builder_ms)"
    foreach ($role in @('desktop', 'backend', 'webview')) {
      $observation = $result.resources[$role]
      Write-Host "Hosted startup resources: round=$($result.round); sample=$($result.sample); role=$role; count=$($observation.count); complete=$($observation.complete); cpu_ms=$($observation.cpu_ms); process_elapsed_sum_ms=$($observation.process_elapsed_sum_ms); sample_after_input_ms=$($result.sample_window.after_input_ms); sample_duration_ms=$($result.sample_window.duration_ms); working_set_sum_bytes=$($observation.working_set_sum_bytes)"
    }
  }
  # Publish only fixed labels and numeric observations after all probes finish.
  # The separate control step can then compare medians on this same runner.
  if (-not $PSBoundParameters.ContainsKey('Round') -and $env:GITHUB_ENV) {
    $comparisonSamples = @($results | Select-Object round, sample, input_ms, hidden_builder_ms)
    $summary = ConvertTo-Json -InputObject $comparisonSamples -Compress -Depth 5
    "OMNIX_STARTUP_PRODUCT_SAMPLES=$summary" >> $env:GITHUB_ENV
  }
  Write-Host 'Three fixed pairs use the same installed app and exact enabled-input probe. Each first process uses a fresh synthetic WebView data directory; each second reuses it after process exit. OS caches, antivirus and runtime installation are uncontrolled. This is not an OS-cold measurement.'
  Write-Host 'Resource observations are post-input cumulative CPU and summed process lifetimes, not builder-interval CPU. Parallel CPU can exceed elapsed time. Shared pages may be counted more than once. Incomplete groups are unavailable.'
  if ($PSBoundParameters.ContainsKey('Round')) { $results | Select-Object round, sample, input_ms, hidden_builder_ms }
} finally {
  try {
    if ($desktop -and -not $desktop.HasExited) {
      if ([OmnixInputWindow]::RequestExactClose($desktop.Id, 'OMNI-X')) { [void]$desktop.WaitForExit(20000) }
      if (-not $desktop.HasExited) {
        Write-Warning 'Startup diagnostic failed to close gracefully; terminating only its owned process tree'
        $desktop.Kill($true)
        [void]$desktop.WaitForExit(5000)
      }
    }
  } finally {
    foreach ($handle in $handles) { $handle.Dispose() }
    if ($desktop) { $desktop.Dispose() }
    $env:WEBVIEW2_USER_DATA_FOLDER = $previousUdf
    $env:OMNIX_DATA_DIR = $previousData
    $env:OMNIX_VAULT_DIR = $previousVault
  }
  # The disposable runner owns this fixture. Do not remove any existing data.
}
