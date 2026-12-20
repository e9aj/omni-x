function Get-OmnixInterleavedOrder {
  foreach ($round in 1..3) {
    $kinds = if ($round % 2) { @('product', 'control') } else { @('control', 'product') }
    foreach ($kind in $kinds) { [pscustomobject]@{ round = $round; kind = $kind } }
  }
}
