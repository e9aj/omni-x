function Test-OmnixLayoutRegionPosition {
  param(
    [double]$RootLeft,
    [double]$RootWidth,
    [double]$RegionLeft,
    [double]$Minimum
  )

  foreach ($value in @($RootLeft, $RootWidth, $RegionLeft, $Minimum)) {
    if ([double]::IsNaN($value) -or [double]::IsInfinity($value)) { return $false }
  }
  if ($RootWidth -le 0 -or $Minimum -lt 0 -or $Minimum -gt 1) { return $false }
  return $RegionLeft -ge ($RootLeft + ($RootWidth * $Minimum))
}
