# Controlled, local-only Windows LPAC regression. It does not enable any
# OMNI-X tool, contact an external target, or use real credentials.
$ErrorActionPreference = 'Stop'
if (-not $IsWindows) { throw 'Windows LPAC boundary tests require Windows' }

Add-Type -Path (Join-Path $PSScriptRoot 'WindowsAppContainerProbe.cs')
$probe = [WindowsAppContainerProbe]::new()
$fixture = Join-Path $probe.Folder 'omnix-lpac-fixture.exe'
$inside = Join-Path $probe.Folder 'inside.txt'
$marker = Join-Path $probe.Folder 'marker.txt'
$ciphertext = Join-Path $probe.Folder 'synthetic.dpapi'
$outside = Join-Path $env:TEMP ('omnix-lpac-outside-' + [guid]::NewGuid().ToString('N') + '.txt')
$listener = $null
try {
  & rustc -O --edition=2021 (Join-Path $PSScriptRoot 'windows_isolation_fixture.rs') -o $fixture
  if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $fixture)) { throw 'Native LPAC fixture did not compile' }
  [IO.File]::WriteAllText($inside, 'profile fixture')
  [IO.File]::WriteAllText($outside, 'outside fixture')
  if (-not [IO.File]::ReadAllText($inside) -or -not [IO.File]::ReadAllText($outside)) { throw 'Host file positive control failed' }
  $protected = [Security.Cryptography.ProtectedData]::Protect([byte[]]@(42), $null,
    [Security.Cryptography.DataProtectionScope]::CurrentUser)
  [IO.File]::WriteAllBytes($ciphertext, $protected)
  $unprotected = [Security.Cryptography.ProtectedData]::Unprotect([IO.File]::ReadAllBytes($ciphertext), $null,
    [Security.Cryptography.DataProtectionScope]::CurrentUser)
  if ($unprotected.Length -ne 1 -or $unprotected[0] -ne 42) { throw 'Host DPAPI positive control failed' }
  if (-not [WindowsAppContainerProbe]::CanReadProcess([uint32]$PID)) { throw 'Host process positive control failed' }

  $writeExit = $probe.Run($fixture, ('write "' + $marker + '"'), 10000)
  if ($writeExit -ne 0 -or -not (Test-Path -LiteralPath $marker)) { throw "Native LPAC fixture did not execute and write its own marker: $writeExit" }
  if ($probe.Run($fixture, ('read "' + $inside + '"'), 10000) -ne 0) { throw 'LPAC could not read its own fixture; filesystem denial cannot be evaluated' }
  $outsideExit = $probe.Run($fixture, ('read "' + $outside + '"'), 10000)
  if ($outsideExit -ne 20) { throw "LPAC read outside its profile: exit=$outsideExit" }

  $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
  $listener.Start()
  $port = ([Net.IPEndPoint]$listener.LocalEndpoint).Port
  $hostConnection = [Net.Sockets.TcpClient]::new()
  try { $hostConnection.Connect([Net.IPAddress]::Loopback, $port) }
  finally { $hostConnection.Dispose() }
  if (-not $listener.Pending()) { throw 'Host loopback positive control failed' }
  $accepted = $listener.AcceptTcpClient()
  $accepted.Dispose()
  $networkExit = $probe.Run($fixture, ('loopback ' + $port), 10000)
  if ($networkExit -ne 30 -or $listener.Pending()) { throw "LPAC reached local network listener: exit=$networkExit" }

  $processExit = $probe.Run($fixture, ('process ' + $PID), 10000)
  if ($processExit -ne 40) { throw "LPAC opened host process memory/query handle: exit=$processExit" }
  $dpapiExit = $probe.Run($fixture, ('dpapi "' + $ciphertext + '"'), 10000)
  if ($dpapiExit -ne 50) { throw "LPAC did not enforce user credential isolation: exit=$dpapiExit" }
  Write-Host 'LPAC local fixture passed: token and Job Object verified before execution; profile access allowed; outside file, loopback, process and synthetic DPAPI access denied'
} finally {
  if ($listener) { $listener.Stop() }
  foreach ($path in @($fixture, $inside, $marker, $ciphertext, $outside)) {
    if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Force }
  }
  $probe.Dispose()
}
