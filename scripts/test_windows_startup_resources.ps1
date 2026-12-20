$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'windows_startup_resources.ps1')

# The test observes only its own PowerShell process.
$self = [Diagnostics.Process]::GetCurrentProcess()
try {
  $entry = [pscustomobject]@{ id = $self.Id; name = $self.ProcessName + '.exe'; role = 'desktop' }
  $result = Get-OmnixStartupResourceObservation @($entry) $self.StartTime
  if (-not $result.desktop.complete -or $result.desktop.count -ne 1 -or
      $result.desktop.cpu_ms -lt 0 -or $result.desktop.working_set_sum_bytes -le 0 -or
      $result.backend.complete -or $null -ne $result.backend.cpu_ms) { throw 'Startup resource observation failed' }
  $rejected = $false
  try { Get-OmnixStartupResourceObservation @($entry, $entry) $self.StartTime | Out-Null } catch { $rejected = $true }
  if (-not $rejected) { throw 'Duplicate startup process was accepted' }
  $wrong = [pscustomobject]@{ id = $self.Id; name = 'different.exe'; role = 'webview' }
  $result = Get-OmnixStartupResourceObservation @($wrong) $self.StartTime
  if ($result.webview.complete -or $null -ne $result.webview.working_set_sum_bytes) { throw 'Changed process identity was accepted' }
} finally { $self.Dispose() }
Write-Host 'Startup resource observation checks passed'
