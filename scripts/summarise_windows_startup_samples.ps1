param(
  [Parameter(Mandatory)][object[]]$InputSamples,
  [Parameter(Mandatory)][long]$InitialInputMs,
  [long]$WarmInputMs = -1,
  [object[]]$BuilderSamples = @()
)

# Repeated samples are warm-cache process launches. The existing probe starts
# accessibility inspection after authenticated backend readiness, so its
# observations are upper bounds when input was already available.
if ($InitialInputMs -lt 0 -or $InitialInputMs -gt 90000 -or $WarmInputMs -lt -1 -or
    $WarmInputMs -gt 45000 -or $InputSamples.Count -gt 100 -or $BuilderSamples.Count -gt 100) {
  throw 'Startup sample bounds are invalid'
}
$values = @()
$missing = 0
foreach ($sample in $InputSamples) {
  if ([string]$sample -eq 'unavailable') { $missing++; continue }
  $value = 0L
  if (-not [long]::TryParse([string]$sample, [ref]$value) -or $value -lt 0 -or $value -gt 90000) {
    throw 'Startup sample is invalid'
  }
  $values += $value
}
$sorted = @($values | Sort-Object)
if ($sorted.Count -eq 0) {
  Write-Output "Startup sample distribution: initial_ms=$InitialInputMs warm_ms=$WarmInputMs repeated_valid=0 repeated_unavailable=$missing"
} else {
  $middle = [int][Math]::Floor($sorted.Count / 2)
  $median = if ($sorted.Count % 2) { [double]$sorted[$middle] } else {
    ([double]$sorted[$middle - 1] + [double]$sorted[$middle]) / 2
  }
  $p90 = $sorted[[int][Math]::Ceiling(0.9 * $sorted.Count) - 1]
  Write-Output "Startup sample distribution: initial_ms=$InitialInputMs warm_ms=$WarmInputMs repeated_valid=$($sorted.Count) repeated_unavailable=$missing min_ms=$($sorted[0]) median_ms=$median p90_ms=$p90 max_ms=$($sorted[-1])"
}
$builders = @()
$builderMissing = 0
foreach ($sample in $BuilderSamples) {
  if ([string]$sample -eq 'unavailable') { $builderMissing++; continue }
  $value = 0L
  if (-not [long]::TryParse([string]$sample, [ref]$value) -or $value -lt 0 -or $value -gt 90000) {
    throw 'WebView builder sample is invalid'
  }
  $builders += $value
}
if ($builders.Count -gt 0) {
  $sortedBuilders = @($builders | Sort-Object)
  $middle = [int][Math]::Floor($sortedBuilders.Count / 2)
  $median = if ($sortedBuilders.Count % 2) { [double]$sortedBuilders[$middle] } else {
    ([double]$sortedBuilders[$middle - 1] + [double]$sortedBuilders[$middle]) / 2
  }
  $p90 = $sortedBuilders[[int][Math]::Ceiling(0.9 * $sortedBuilders.Count) - 1]
  Write-Output "Repeated hidden WebView builder duration: valid=$($sortedBuilders.Count) unavailable=$builderMissing min_ms=$($sortedBuilders[0]) median_ms=$median p90_ms=$p90 max_ms=$($sortedBuilders[-1])"
} else {
  Write-Output "Repeated hidden WebView builder duration: valid=0 unavailable=$builderMissing"
}
Write-Output 'Initial and warm samples use their existing probes. Repeated input observations follow backend readiness and are upper bounds; OS caches were not reset.'
