$ErrorActionPreference = 'Stop'
$summary = Join-Path $PSScriptRoot 'summarise_lpac_applocker.ps1'
$pidFile = Join-Path ([System.IO.Path]::GetTempPath()) ("omnix-lpac-applocker-" + [guid]::NewGuid().ToString('N') + '.txt')
function New-SyntheticEvent([int]$id, [string]$xml) {
  $event = [pscustomobject]@{ Id = $id; XmlText = $xml }
  $event | Add-Member -MemberType ScriptMethod -Name ToXml -Value { $this.XmlText }
  return $event
}
function New-SyntheticXml([int]$eventPid, [string]$path) {
  $safePath = [System.Security.SecurityElement]::Escape($path)
  return "<Event><UserData><RuleAndFileData><TargetProcessId>$eventPid</TargetProcessId><FullFilePath>$safePath</FullFilePath><RuleName>owner-private-rule</RuleName></RuleAndFileData></UserData></Event>"
}
try {
  Set-Content -LiteralPath $pidFile -Value '4242' -Encoding ascii
  $global:OmnixSyntheticAppLockerEvents = @(
    (New-SyntheticEvent 8004 (New-SyntheticXml 4242 'C:\private\owner-secret\python313.dll')),
    (New-SyntheticEvent 8003 (New-SyntheticXml 4242 'C:\private\owner-secret\other.dll')),
    (New-SyntheticEvent 8004 (New-SyntheticXml 9999 'C:\private\owner-secret\python313.dll')),
    (New-SyntheticEvent 8004 '<!DOCTYPE Event [<!ENTITY secret SYSTEM "file:///C:/private/owner-secret.txt">]><Event><UserData><TargetProcessId>4242</TargetProcessId><FullFilePath>&secret;</FullFilePath></UserData></Event>')
  )
  function Get-WinEvent {
    param($FilterHashtable, $MaxEvents, $ErrorAction)
    foreach ($event in $global:OmnixSyntheticAppLockerEvents) { $event }
  }
  $result = & $summary -StartUtc ([DateTime]::UtcNow.AddMinutes(-1).ToString('O')) -PidFile $pidFile 6>&1 | Out-String
  if ($result -notmatch 'pid_correlated_events=2 malformed_or_oversized=1' -or
      $result -notmatch 'enforced_block/python_runtime count=1' -or
      $result -notmatch 'audit_only/other_dll count=1' -or
      $result -match 'owner-secret|private-rule|C:\\private|file:///') {
    throw 'Synthetic LPAC AppLocker correlation or redaction failed'
  }
  Write-Output 'Synthetic LPAC AppLocker correlation, DTD rejection and redaction passed'
  function Get-WinEvent {
    param($FilterHashtable, $MaxEvents, $ErrorAction)
    throw 'C:\private\owner-secret.txt: synthetic log access failure'
  }
  $unavailable = & $summary -StartUtc ([DateTime]::UtcNow.AddMinutes(-1).ToString('O')) -PidFile $pidFile 6>&1 | Out-String
  if ($unavailable -notmatch 'events unavailable' -or $unavailable -match 'owner-secret|C:\\private') {
    throw 'Synthetic LPAC AppLocker unavailable-log redaction failed'
  }
  Write-Output 'Synthetic LPAC AppLocker unavailable-log redaction passed'
} finally {
  Remove-Item -LiteralPath $pidFile -ErrorAction SilentlyContinue
  Remove-Variable -Name OmnixSyntheticAppLockerEvents -Scope Global -ErrorAction SilentlyContinue
}
