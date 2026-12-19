$ErrorActionPreference = 'Stop'
$summary = Join-Path $PSScriptRoot 'summarise_lpac_fileio_trace.ps1'
$pidFile = Join-Path ([System.IO.Path]::GetTempPath()) ("omnix-lpac-fileio-" + [guid]::NewGuid().ToString('N') + '.txt')
try {
  Set-Content -LiteralPath $pidFile -Value '4242' -Encoding ascii
  # FileIo_Create (64) and FileIo_OpEnd (76) have unnamed properties in the
  # hosted trace. The completion may carry a non-worker event-header PID.
  $global:OmnixSyntheticFileIoEvents = @(
    [pscustomobject]@{ Id = 100060; Opcode = 64; ProcessId = 4242; Properties = @(
      [pscustomobject]@{ Value = [uint64]12345 },
      [pscustomobject]@{ Value = 0 }, [pscustomobject]@{ Value = 0 },
      [pscustomobject]@{ Value = 0 }, [pscustomobject]@{ Value = 0 },
      [pscustomobject]@{ Value = 0 },
      [pscustomobject]@{ Value = 'C:\fixture\_internal\python313.dll' }
    ) },
    [pscustomobject]@{ Id = 100073; Opcode = 76; ProcessId = 4; Properties = @(
      [pscustomobject]@{ Value = [uint64]12345 },
      [pscustomobject]@{ Value = 0 },
      [pscustomobject]@{ Value = [uint32]3221225506 }
    ) }
  )
  function Get-WinEvent {
    param($Path, [switch]$Oldest, $FilterXPath, $MaxEvents, $ErrorAction)
    foreach ($event in $global:OmnixSyntheticFileIoEvents) { $event }
  }
  $result = & $summary -TracePath $summary -PidFile $pidFile 6>&1 | Out-String
  if ($result -notmatch 'worker_creates_with_irp=1' -or $result -notmatch 'matched_statuses=1' -or
      $result -notmatch 'python313\.dll status=0xc0000022 count=1' -or $result -match 'C:\\fixture') {
    throw 'Synthetic LPAC File I/O summary did not correlate and redact the expected denial'
  }
  Write-Output 'Synthetic LPAC File I/O correlation passed'
} finally {
  Remove-Item -LiteralPath $pidFile -ErrorAction SilentlyContinue
  Remove-Variable -Name OmnixSyntheticFileIoEvents -Scope Global -ErrorAction SilentlyContinue
}
