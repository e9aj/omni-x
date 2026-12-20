$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'windows_startup_interleaved_order.ps1')
. (Join-Path $PSScriptRoot 'compare_windows_startup_control.ps1')
$order = @(Get-OmnixInterleavedOrder)
$expected = @('1:product', '1:control', '2:control', '2:product', '3:product', '3:control')
$actual = @($order | ForEach-Object { "$($_.round):$($_.kind)" })
if (($actual -join ',') -ne ($expected -join ',')) { throw 'Interleaved order changed' }
$product = @()
$control = @()
foreach ($round in 1..3) {
  foreach ($label in @('first-process-fresh-udf', 'second-process-same-udf')) {
    $product += [pscustomobject]@{ round = $round; sample = $label; input_ms = 9000 * $round; hidden_builder_ms = 100 * $round }
    $control += [pscustomobject]@{ round = $round; label = $label; input = 8000 * $round; builder = 100 * $round }
  }
}
$result = @(Get-OmnixStartupComparison -Product $product -Control $control)
if ($result.Count -ne 2 -or $result[0].product_input_ms -ne 18000) { throw 'Interleaved samples were not retained' }
$rejected = $false
try { Get-OmnixStartupComparison -Product $product[0..4] -Control $control | Out-Null } catch { $rejected = $true }
if (-not $rejected) { throw 'Incomplete sample set accepted' }
Write-Host 'Interleaved startup order and completeness checks passed'
