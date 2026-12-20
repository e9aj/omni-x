function Get-OmnixStartupResourceObservation([object[]]$Processes, [datetime]$DesktopStarted) {
  # Only identifiers from the caller's owned process-tree snapshot are accepted.
  # CPU is cumulative since process creation. Working sets may share pages.
  $roles = @{}
  foreach ($role in @('desktop', 'backend', 'webview')) {
    $roles[$role] = @{ count = 0; cpu_ms = [long]0; process_elapsed_sum_ms = [long]0; working_set_sum_bytes = [long]0; complete = $true }
  }
  $seen = [Collections.Generic.HashSet[int]]::new()
  foreach ($entry in $Processes) {
    if ($entry.role -notin @('desktop', 'backend', 'webview') -or [int]$entry.id -le 0 -or
        -not $seen.Add([int]$entry.id)) { throw 'Invalid owned startup process observation' }
    $group = $roles[$entry.role]
    $group.count++
    $process = $null
    try {
      $process = [Diagnostics.Process]::GetProcessById([int]$entry.id)
      [void]$process.Handle
      $process.Refresh()
      if ($process.ProcessName -ine [IO.Path]::GetFileNameWithoutExtension([string]$entry.name) -or
          $process.StartTime.ToUniversalTime() -lt $DesktopStarted.ToUniversalTime().AddSeconds(-1)) {
        throw 'Owned process identity changed'
      }
      # Process lifetime and CPU are measured at the same post-input sample.
      # Parallel processes may accumulate more CPU than elapsed wall time.
      $age = ([DateTime]::UtcNow - $process.StartTime.ToUniversalTime()).TotalMilliseconds
      if ($age -lt 0 -or $age -gt 180000) { throw 'Owned process lifetime exceeds the sample bound' }
      $group.process_elapsed_sum_ms += [long][Math]::Round($age)
      $group.cpu_ms += [long][Math]::Round($process.TotalProcessorTime.TotalMilliseconds)
      $group.working_set_sum_bytes += [long]$process.WorkingSet64
    } catch { $group.complete = $false }
    finally { if ($process) { $process.Dispose() } }
  }
  foreach ($role in @('desktop', 'backend', 'webview')) {
    if ($roles[$role].count -eq 0 -or -not $roles[$role].complete) {
      $roles[$role].cpu_ms = $null
      $roles[$role].process_elapsed_sum_ms = $null
      $roles[$role].working_set_sum_bytes = $null
      $roles[$role].complete = $false
    }
  }
  return $roles
}

function Get-OmnixStartupSampleWindow([long]$InputMs, [long]$SampleStartMs, [long]$SampleEndMs) {
  # These offsets share the launch stopwatch. Sampling occurs after the input
  # timer has been recorded and is never part of the readiness measurement.
  if ($InputMs -lt 0 -or $InputMs -gt 90000 -or $SampleStartMs -lt $InputMs -or
      $SampleEndMs -lt $SampleStartMs -or $SampleEndMs -gt 180000) {
    throw 'Startup resource sample window is invalid'
  }
  [pscustomobject]@{ after_input_ms = $SampleStartMs - $InputMs; duration_ms = $SampleEndMs - $SampleStartMs }
}
