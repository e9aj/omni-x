param(
  [Parameter(Mandatory)][long]$ColdInputMs,
  [Parameter(Mandatory)][long]$HiddenWebviewMs,
  [Parameter(Mandatory)][long]$BackendSpawnMs,
  [Parameter(Mandatory)][string[]]$RoleOffsets,
  [Parameter(Mandatory)][long]$BuilderStartMs,
  [long]$WarmInputMs = -1
)

# Run only after the normal cold and warm accessible-input probes. Inputs are
# fixed numeric offsets; never accept or print a process command line or path.
if ($ColdInputMs -lt 0 -or $HiddenWebviewMs -lt 0 -or $BuilderStartMs -lt 0 -or $BuilderStartMs -gt $HiddenWebviewMs -or $BackendSpawnMs -lt 0 -or $BackendSpawnMs -gt 90000 -or
    $ColdInputMs -lt $HiddenWebviewMs -or $ColdInputMs -gt 90000 -or
    $WarmInputMs -lt -1 -or $WarmInputMs -gt 45000 -or $RoleOffsets.Count -gt 20) {
  throw 'Startup phase offsets are invalid'
}

$byRole = @{}
foreach ($entry in $RoleOffsets) {
  if ($entry -notmatch '^(browser|crashpad-handler|gpu-process|renderer|utility|other-child|unavailable)=([0-9]{1,6})$') {
    throw 'Startup process role input is invalid'
  }
  $role = $Matches[1]
  $offset = [long]$Matches[2]
  if ($offset -gt 90000) { throw 'Startup process offset is invalid' }
  if (-not $byRole.ContainsKey($role) -or $offset -lt $byRole[$role]) { $byRole[$role] = $offset }
}

function Phase([string]$first, [string]$second) {
  if (-not $byRole.ContainsKey($first) -or -not $byRole.ContainsKey($second)) { return 'unavailable' }
  $elapsed = $byRole[$second] - $byRole[$first]
  if ($elapsed -lt 0) { return 'unordered' }
  return [string]$elapsed
}

$browserToGpu = Phase 'browser' 'gpu-process'
$gpuToRenderer = Phase 'gpu-process' 'renderer'
$rendererToBuilder = if ($byRole.ContainsKey('renderer')) {
  [string][Math]::Max(0, $HiddenWebviewMs - $byRole.renderer)
} else { 'unavailable' }
$warm = if ($WarmInputMs -ge 0) { [string]$WarmInputMs } else { 'unavailable' }
$postBuilder = [Math]::Max(0, $ColdInputMs - $HiddenWebviewMs)
Write-Output "WebView startup phase summary: cold_accessible_input_ms=$ColdInputMs hidden_builder_start_ms=$BuilderStartMs hidden_builder_complete_ms=$HiddenWebviewMs hidden_builder_duration_ms=$($HiddenWebviewMs - $BuilderStartMs) post_builder_to_input_ms=$postBuilder warm_accessible_input_ms=$warm browser_to_gpu_ms=$browserToGpu gpu_to_renderer_ms=$gpuToRenderer renderer_to_builder_complete_ms=$rendererToBuilder backend_spawn_ms=$BackendSpawnMs"
Write-Output 'WebView phase offsets are observations, not a causal attribution to WebView, packaging, antivirus or the runner; cold and warm use the unchanged installed-app accessible-input probes.'
