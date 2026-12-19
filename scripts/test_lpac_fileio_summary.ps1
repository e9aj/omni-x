$ErrorActionPreference = 'Stop'
$summary = Join-Path $PSScriptRoot 'summarise_lpac_fileio_trace.ps1'
$pidFile = Join-Path ([System.IO.Path]::GetTempPath()) ("omnix-lpac-fileio-" + [guid]::NewGuid().ToString('N') + '.txt')
try {
  Set-Content -LiteralPath $pidFile -Value '4242' -Encoding ascii
  # Exercise legacy MOF and modern Kernel-File manifest event IDs. A
  # completion may carry a non-worker event-header PID.
  $global:OmnixSyntheticFileIoEvents = @(
    [pscustomobject]@{ ProviderName = 'Windows Kernel Trace'; Id = 0; Opcode = 64; ProcessId = 4242; Properties = @(
      [pscustomobject]@{ Value = [uint64]12345 },
      [pscustomobject]@{ Value = 0 }, [pscustomobject]@{ Value = 0 },
      [pscustomobject]@{ Value = 0 }, [pscustomobject]@{ Value = 0 },
      [pscustomobject]@{ Value = 0 },
      [pscustomobject]@{ Value = 'C:\fixture\_internal\python313.dll' }
    ) },
    [pscustomobject]@{ ProviderName = 'Windows Kernel Trace'; Id = 0; Opcode = 76; ProcessId = 4; Properties = @(
      [pscustomobject]@{ Value = [uint64]12345 },
      [pscustomobject]@{ Value = 0 },
      [pscustomobject]@{ Value = [uint32]3221225506 }
    ) },
    [pscustomobject]@{ ProviderName = 'Microsoft-Windows-Kernel-File'; Id = 12; Opcode = 0; ProcessId = 4242; Properties = @(
      [pscustomobject]@{ Value = [uint64]54321 },
      [pscustomobject]@{ Value = 0 }, [pscustomobject]@{ Value = 0 },
      [pscustomobject]@{ Value = 0 }, [pscustomobject]@{ Value = 0 },
      [pscustomobject]@{ Value = 0 },
      [pscustomobject]@{ Value = 'C:\fixture\_internal\vcruntime140.dll' }
    ) },
    [pscustomobject]@{ ProviderName = 'Microsoft-Windows-Kernel-File'; Id = 24; Opcode = 0; ProcessId = 4; Properties = @(
      [pscustomobject]@{ Value = [uint64]54321 },
      [pscustomobject]@{ Value = 0 },
      [pscustomobject]@{ Value = [uint32]3221225506 }
    ) },
    [pscustomobject]@{ ProviderName = 'Unrelated-Provider'; Id = 0; Opcode = 64; ProcessId = 4242; Properties = @(
      [pscustomobject]@{ Value = [uint64]99999 },
      [pscustomobject]@{ Value = 0 }, [pscustomobject]@{ Value = 0 },
      [pscustomobject]@{ Value = 0 }, [pscustomobject]@{ Value = 0 },
      [pscustomobject]@{ Value = 0 },
      [pscustomobject]@{ Value = 'C:\private\unrelated-secret.dll' }
    ) }
  )
  function Get-WinEvent {
    param($Path, [switch]$Oldest, $FilterXPath, $MaxEvents, $ErrorAction)
    foreach ($event in $global:OmnixSyntheticFileIoEvents) { $event }
  }
  $result = & $summary -TracePath $summary -PidFile $pidFile 6>&1 | Out-String
  if ($result -notmatch 'worker_creates_with_irp=2' -or $result -notmatch 'matched_statuses=2' -or
      $result -notmatch 'python313\.dll status=0xc0000022 count=1' -or
      $result -notmatch 'vcruntime140\.dll status=0xc0000022 count=1' -or
      $result -match 'unrelated-secret\.dll status=|C:\\fixture|C:\\private') {
    throw "Synthetic LPAC File I/O summary did not correlate and redact the expected denial: $result"
  }
  Write-Output 'Synthetic LPAC File I/O correlation passed'
  function Get-WinEvent {
    param($Path, [switch]$Oldest, $FilterXPath, $MaxEvents, $ErrorAction)
    throw 'C:\private\owner-secret.txt: synthetic ETL decode failure'
  }
  $errorSummary = & $summary -TracePath $summary -PidFile $pidFile 6>&1 | Out-String
  if ($errorSummary -notmatch 'LPAC File I/O decoder error: type=' -or
      $errorSummary -match 'owner-secret|C:\\private|synthetic ETL decode failure') {
    throw 'Synthetic LPAC File I/O decoder failure was not safely classified and redacted'
  }
  Write-Output 'Synthetic LPAC File I/O decoder redaction passed'
} finally {
  Remove-Item -LiteralPath $pidFile -ErrorAction SilentlyContinue
  Remove-Variable -Name OmnixSyntheticFileIoEvents -Scope Global -ErrorAction SilentlyContinue
}
