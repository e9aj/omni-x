param(
    [Parameter(Mandatory = $true)][string]$SourceRuntime,
    [Parameter(Mandatory = $true)][string]$PackagedRuntime
)

$ErrorActionPreference = 'Stop'

# Preserve the original signed CPython runtime. Diagnostic image copies must
# never be substituted into the application package.
$source = (Resolve-Path -LiteralPath $SourceRuntime).Path
$packaged = (Resolve-Path -LiteralPath $PackagedRuntime).Path
if ($source -eq $packaged) { throw 'Source and packaged runtimes must be distinct files' }
foreach ($file in @($source, $packaged)) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw 'Python runtime is unavailable' }
    $signature = Get-AuthenticodeSignature -LiteralPath $file
    if ($signature.Status -ne 'Valid' -or -not $signature.SignerCertificate -or
        $signature.SignerCertificate.GetNameInfo('SimpleName', $false) -ne 'Python Software Foundation') {
        throw 'Python runtime does not have a valid Python Software Foundation signature'
    }
}
$sourceHash = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash
$packagedHash = (Get-FileHash -LiteralPath $packaged -Algorithm SHA256).Hash
if ($sourceHash -ne $packagedHash) { throw 'Packaged Python runtime differs from its signed source' }
Write-Host 'Packaged Python runtime signature and SHA-256 match the trusted source'
