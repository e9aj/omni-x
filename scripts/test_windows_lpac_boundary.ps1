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
$allPackages = Join-Path $env:TEMP ('omnix-lpac-all-packages-' + [guid]::NewGuid().ToString('N') + '.txt')
$listener = $null
$nativeHost = $null
$elapsed = [Diagnostics.Stopwatch]::StartNew()
function Report-Stage([string]$name) {
  Write-Host ("LPAC fixture stage: {0} ({1} ms)" -f $name, $elapsed.ElapsedMilliseconds)
}
try {
  Report-Stage 'compile native fixture'
  & rustc -O --edition=2021 (Join-Path $PSScriptRoot 'windows_isolation_fixture.rs') -o $fixture
  if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $fixture)) { throw 'Native LPAC fixture did not compile' }
  Report-Stage 'host controls'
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

  Report-Stage 'LPAC profile and filesystem'
  $writeExit = $probe.Run($fixture, ('write "' + $marker + '"'), 10000)
  if ($writeExit -ne 0 -or -not (Test-Path -LiteralPath $marker)) { throw "Native LPAC fixture did not execute and write its own marker: $writeExit" }
  if ($probe.Run($fixture, ('read "' + $inside + '"'), 10000) -ne 0) { throw 'LPAC could not read its own fixture; filesystem denial cannot be evaluated' }
  $outsideExit = $probe.Run($fixture, ('read "' + $outside + '"'), 10000)
  if ($outsideExit -ne 20) { throw "LPAC read outside its profile: exit=$outsideExit" }
  # An ordinary AppContainer may read an object explicitly granted to ALL
  # APPLICATION PACKAGES. LPAC must not inherit that grant. This differential
  # proves the restrictive policy actually took effect in the child token.
  [IO.File]::WriteAllText($allPackages, 'synthetic package ACL fixture')
  $acl = Get-Acl -LiteralPath $allPackages
  $acl.SetAccessRuleProtection($true, $false)
  $userSid = [Security.Principal.WindowsIdentity]::GetCurrent().User
  $packageSid = [Security.Principal.SecurityIdentifier]::new('S-1-15-2-1')
  $allow = [Security.AccessControl.AccessControlType]::Allow
  $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new($userSid,
    [Security.AccessControl.FileSystemRights]::FullControl, $allow))
  $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new($packageSid,
    [Security.AccessControl.FileSystemRights]::Read, $allow))
  Set-Acl -LiteralPath $allPackages -AclObject $acl
  if (-not [IO.File]::ReadAllText($allPackages)) { throw 'Host package ACL positive control failed' }
  $regularExit = $probe.RunRegularForControl($fixture, ('read "' + $allPackages + '"'), 10000)
  if ($regularExit -ne 0) { throw "Ordinary AppContainer could not read synthetic ALL APPLICATION PACKAGES fixture: exit=$regularExit" }
  $lpacExit = $probe.Run($fixture, ('read "' + $allPackages + '"'), 10000)
  if ($lpacExit -ne 20) { throw "LPAC retained ordinary ALL APPLICATION PACKAGES access: exit=$lpacExit" }

  Report-Stage 'loopback controls'
  $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
  $listener.Start()
  $port = ([Net.IPEndPoint]$listener.LocalEndpoint).Port
  $hostConnection = [Net.Sockets.TcpClient]::new()
  try {
    $hostConnect = $hostConnection.ConnectAsync([Net.IPAddress]::Loopback, $port)
    if (-not $hostConnect.Wait(5000)) { throw 'Managed host loopback positive control timed out while connecting' }
    [void]$hostConnect.GetAwaiter().GetResult()
  }
  finally { $hostConnection.Dispose() }
  if (-not $listener.Pending()) { throw 'Host loopback positive control failed' }
  Report-Stage 'managed host loopback connected'
  $acceptedTask = $listener.AcceptTcpClientAsync()
  if (-not $acceptedTask.Wait(5000)) { throw 'Managed host loopback positive control timed out while accepting' }
  $accepted = $acceptedTask.Result
  $accepted.Dispose()
  Report-Stage 'native host loopback launch'
  $nativeStart = [Diagnostics.ProcessStartInfo]::new($fixture, "loopback $port")
  $nativeStart.UseShellExecute = $false
  $nativeStart.CreateNoWindow = $true
  $nativeHost = [Diagnostics.Process]::Start($nativeStart)
  if (-not $nativeHost) { throw 'Native Winsock loopback positive control could not start' }
  if (-not $nativeHost.WaitForExit(5000)) {
    $nativeHost.Kill()
    [void]$nativeHost.WaitForExit(5000)
    throw 'Native Winsock loopback positive control timed out'
  }
  if ($nativeHost.ExitCode -ne 0 -or -not $listener.Pending()) { throw "Native Winsock loopback positive control failed: exit=$($nativeHost.ExitCode)" }
  Report-Stage 'native host loopback connected'
  $acceptedTask = $listener.AcceptTcpClientAsync()
  if (-not $acceptedTask.Wait(5000)) { throw 'Native Winsock loopback positive control timed out while accepting' }
  $accepted = $acceptedTask.Result
  $accepted.Dispose()
  Report-Stage 'LPAC loopback denial'
  $networkExit = $probe.Run($fixture, ('loopback ' + $port), 10000)
  # On one Windows host LPAC socket creation returned Win32 107 instead of
  # WSAEACCES. Both are observed socket-creation failures; the native host
  # positive control and listener non-acceptance remain mandatory.
  if ($networkExit -notin @(30, 30107) -or $listener.Pending()) { throw "LPAC reached local network listener or its denial was unrecognised: exit=$networkExit" }

  Report-Stage 'process and child boundary'
  $processExit = $probe.Run($fixture, ('process ' + $PID), 10000)
  if ($processExit -ne 40) { throw "LPAC opened host process memory/query handle: exit=$processExit" }
  $ordinaryChildExit = $probe.RunRegularForControl($fixture, 'child ignored', 10000)
  if ($ordinaryChildExit -ne 0) { throw "Ordinary AppContainer child-process positive control failed: exit=$ordinaryChildExit" }
  $restrictedChildExit = $probe.Run($fixture, 'child ignored', 10000)
  if ($restrictedChildExit -ne 60) { throw "LPAC created a child process despite its one-process Job Object limit: exit=$restrictedChildExit" }
  Report-Stage 'synthetic DPAPI boundary'
  $ordinaryDpapiExit = $probe.RunRegularForControl($fixture, ('dpapi "' + $ciphertext + '"'), 10000)
  if ($ordinaryDpapiExit -ne 0) { throw "Ordinary AppContainer synthetic DPAPI positive control failed: exit=$ordinaryDpapiExit" }
  $dpapiExit = $probe.Run($fixture, ('dpapi "' + $ciphertext + '"'), 10000)
  if ($dpapiExit -ne 50) { throw "LPAC did not enforce user credential isolation: exit=$dpapiExit" }
  Write-Host 'LPAC local fixture passed: token and Job Object verified before execution; ordinary package ACL grant excluded; profile access allowed; outside file, loopback, host process, child process and synthetic DPAPI access denied'
} finally {
  Report-Stage 'cleanup'
  if ($nativeHost) {
    if (-not $nativeHost.HasExited) {
      $nativeHost.Kill()
      [void]$nativeHost.WaitForExit(5000)
    }
    $nativeHost.Dispose()
  }
  if ($listener) { $listener.Stop() }
  foreach ($path in @($fixture, $inside, $marker, $ciphertext, $outside, $allPackages)) {
    if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Force }
  }
  $probe.Dispose()
}
