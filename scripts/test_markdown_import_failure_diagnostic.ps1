$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'markdown_import_failure_diagnostic.ps1')

$fixture = 'Synthetic private note content; never print it.'
$expected = [Convert]::ToHexString([System.Security.Cryptography.SHA256]::HashData(
  [System.Text.Encoding]::UTF8.GetBytes($fixture))).ToLowerInvariant()
if ((Get-MarkdownImportReadbackCategory -Note ([pscustomobject]@{ content = $fixture }) -ExpectedSha256 $expected) -cne 'exact_note_saved') {
  throw 'Exact synthetic Markdown readback was not classified as saved'
}
if ((Get-MarkdownImportReadbackCategory -Note ([pscustomobject]@{ content = 'Changed fixture' }) -ExpectedSha256 $expected) -cne 'note_digest_mismatch') {
  throw 'Changed synthetic Markdown readback was not rejected'
}
if ((Get-MarkdownImportReadbackCategory -Note ([pscustomobject]@{ other = $fixture }) -ExpectedSha256 $expected) -cne 'invalid_note_response') {
  throw 'Malformed synthetic Markdown readback was not rejected'
}
try {
  Get-MarkdownImportReadbackCategory -Note ([pscustomobject]@{ content = $fixture }) -ExpectedSha256 'invalid' | Out-Null
  throw 'Malformed expected digest was accepted'
} catch {
  if ($_.Exception.Message -cne 'Markdown diagnostic expected digest is invalid') { throw }
}
Write-Host 'Synthetic Markdown failure classification passed; no note content was emitted'
