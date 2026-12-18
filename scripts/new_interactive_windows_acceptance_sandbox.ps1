param([Parameter(Mandatory)][string]$Installer)

# Generate a disposable, owner-started Windows Sandbox comparison environment.
# Never map the repository, owner data, or an arbitrary installer parent folder.
$ErrorActionPreference = 'Stop'
if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
  throw 'Interactive acceptance Sandbox requires Windows'
}

$source = Get-Item -LiteralPath $Installer -ErrorAction Stop
if ($source.PSIsContainer -or $source.Extension -ne '.exe' -or
    ($source.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
    $source.Length -lt 1 -or $source.Length -gt 2GB) {
  throw 'Choose one regular, bounded Windows development installer EXE'
}
$sourceHash = (Get-FileHash -LiteralPath $source.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
$stage = Join-Path ([IO.Path]::GetFullPath($env:TEMP)) ('omnix-interactive-' + [guid]::NewGuid().ToString('N'))
[void](New-Item -ItemType Directory -Path $stage -ErrorAction Stop)
$stagedInstaller = Join-Path $stage 'OMNI-X-development-installer.exe'
Copy-Item -LiteralPath $source.FullName -Destination $stagedInstaller -ErrorAction Stop
$stagedHash = (Get-FileHash -LiteralPath $stagedInstaller -Algorithm SHA256).Hash.ToLowerInvariant()
if ($stagedHash -cne $sourceHash) { throw 'Staged installer hash differs from the selected source' }

$escapedStage = [Security.SecurityElement]::Escape($stage)
$configuration = @"
<Configuration>
  <Networking>Disable</Networking>
  <ClipboardRedirection>Disable</ClipboardRedirection>
  <AudioInput>Disable</AudioInput>
  <VideoInput>Disable</VideoInput>
  <PrinterRedirection>Disable</PrinterRedirection>
  <MappedFolders>
    <MappedFolder>
      <HostFolder>$escapedStage</HostFolder>
      <SandboxFolder>C:\OMNIX-Installer</SandboxFolder>
      <ReadOnly>true</ReadOnly>
    </MappedFolder>
  </MappedFolders>
  <LogonCommand><Command>explorer.exe C:\OMNIX-Installer</Command></LogonCommand>
</Configuration>
"@
$configPath = Join-Path $stage 'OMNI-X-interactive-acceptance.wsb'
[IO.File]::WriteAllText($configPath, $configuration, [Text.UTF8Encoding]::new($false))
[pscustomobject]@{
  Configuration = $configPath
  Installer = $stagedInstaller
  SHA256 = $stagedHash
  Note = 'Open the .wsb file in an interactive Windows session; compare the exact packaged journeys and cold/warm timings. No Sandbox was launched.'
}
