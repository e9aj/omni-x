$ErrorActionPreference = 'Stop'
# Compile the fixed helper without calling any Windows input API.
$source = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'windows_ui_brain_journey.ps1') -Raw
$match = [regex]::Match($source, "(?s)Add-Type -TypeDefinition @'\r?\n(.*?)\r?\n'@")
if (-not $match.Success) { throw 'Native input helper source unavailable' }
Add-Type -TypeDefinition $match.Groups[1].Value
if ([OmnixUiNativeWindow]::UnicodeChunkLength(('a' * 17), 0) -ne 16 -or
    [OmnixUiNativeWindow]::UnicodeChunkLength(('a' * 15 + [char]0xD83D + [char]0xDE00), 0) -ne 15 -or
    [OmnixUiNativeWindow]::UnicodeChunkLength(('a' + "`n" + 'b'), 0) -ne 1 -or
    [OmnixUiNativeWindow]::UnicodeChunkLength(([string][char]0xD83D), 0) -ne 0 -or
    [OmnixUiNativeWindow]::SendUnicodeText("a`nb", [IntPtr]1)) {
  throw 'Native input chunk planning failed'
}
Write-Host 'Synthetic keyboard encoding checks passed'
