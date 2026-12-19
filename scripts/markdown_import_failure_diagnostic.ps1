function Get-MarkdownImportReadbackCategory {
  param([object]$Note, [Parameter(Mandatory)][string]$ExpectedSha256)
  if ($ExpectedSha256 -cnotmatch '^[a-f0-9]{64}$') { throw 'Markdown diagnostic expected digest is invalid' }
  if ($null -eq $Note -or $Note.content -isnot [string]) { return 'invalid_note_response' }
  $bytes = [System.Text.Encoding]::UTF8.GetBytes([string]$Note.content)
  $actual = [Convert]::ToHexString([System.Security.Cryptography.SHA256]::HashData($bytes)).ToLowerInvariant()
  if ($actual -ceq $ExpectedSha256) { return 'exact_note_saved' }
  return 'note_digest_mismatch'
}
