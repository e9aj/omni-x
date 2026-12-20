$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'windows_startup_resources.ps1')

# The test observes only its own PowerShell process.
$self = [Diagnostics.Process]::GetCurrentProcess()
try {
  $entry = [pscustomobject]@{ id = $self.Id; name = $self.ProcessName + '.exe'; role = 'desktop' }
  $result = Get-OmnixStartupResourceObservation @($entry) $self.StartTime
  if (-not $result.desktop.complete -or $result.desktop.count -ne 1 -or
      $result.desktop.cpu_ms -lt 0 -or $result.desktop.working_set_sum_bytes -le 0 -or
      $result.desktop.process_elapsed_sum_ms -lt 0 -or
      $result.backend.complete -or $null -ne $result.backend.cpu_ms -or
      $null -ne $result.backend.process_elapsed_sum_ms) { throw 'Startup resource observation failed' }
  $rejected = $false
  try { Get-OmnixStartupResourceObservation @($entry, $entry) $self.StartTime | Out-Null } catch { $rejected = $true }
  if (-not $rejected) { throw 'Duplicate startup process was accepted' }
  $wrong = [pscustomobject]@{ id = $self.Id; name = 'different.exe'; role = 'webview' }
  $result = Get-OmnixStartupResourceObservation @($wrong) $self.StartTime
  if ($result.webview.complete -or $null -ne $result.webview.working_set_sum_bytes -or
      $null -ne $result.webview.process_elapsed_sum_ms) { throw 'Changed process identity was accepted' }
  $window = Get-OmnixStartupSampleWindow 1000 1200 1250
  if ($window.after_input_ms -ne 200 -or $window.duration_ms -ne 50) { throw 'Sample window calculation failed' }
  foreach ($values in @(@(-1, 0, 1), @(100, 99, 120), @(100, 120, 119), @(100, 120, 180001))) {
    $rejected = $false
    try { Get-OmnixStartupSampleWindow @values | Out-Null } catch { $rejected = $true }
    if (-not $rejected) { throw 'Invalid sample window was accepted' }
  }
} finally { $self.Dispose() }
Write-Host 'Startup resource observation checks passed'
