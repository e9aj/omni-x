function Test-OmnixStickyHeaderRecovery {
  param(
    [bool]$ExactControl,
    [bool]$InsideVerifiedWindow,
    [int]$RelativeY
  )
  # A covered control can be moved down only within the verified window.
  # External occlusion and any other geometry must fail the normal hit check.
  return (-not $ExactControl -and $InsideVerifiedWindow -and $RelativeY -ge 0 -and $RelativeY -lt 120)
}
