param(
  [Parameter(Mandatory)][long]$ColdInputMs,
  [Parameter(Mandatory)][long]$HiddenWebviewMs,
  [Parameter(Mandatory)][long]$BackendSpawnMs,
  [Parameter(Mandatory)][string[]]$RoleOffsets,
  [Parameter(Mandatory)][long]$BuilderStartMs,
  [long]$WarmInputMs = -1,
  [long]$FrontendFrameMs = -1,
  [long]$FrontendChatMs = -1,
  [long]$PageResponseEndMs = -1,
  [long]$PageDomContentLoadedMs = -1,
  [long]$PageFirstFrameMs = -1,
  [long]$PageEntryReadyMs = -1,
  [long]$NativePageStartMs = -1,
  [long]$NativePageFinishMs = -1,
  [long]$BuilderUiThreadCpuMs = -1,
  [long]$BuilderDesktopCpuMs = -1,
  [long]$BuilderSystemBusyPercent = -1
)

# Run only after the normal cold and warm accessible-input probes. Inputs are
# fixed numeric offsets; never accept or print a process command line or path.
if ($ColdInputMs -lt 0 -or $HiddenWebviewMs -lt 0 -or $BuilderStartMs -lt 0 -or $BuilderStartMs -gt $HiddenWebviewMs -or $BackendSpawnMs -lt 0 -or $BackendSpawnMs -gt 90000 -or
    $ColdInputMs -lt $HiddenWebviewMs -or $ColdInputMs -gt 90000 -or
    $WarmInputMs -lt -1 -or $WarmInputMs -gt 45000 -or $RoleOffsets.Count -gt 20) {
  throw 'Startup phase offsets are invalid'
}

# Native markers use the desktop launch clock. Page timings use the WebView
# navigation clock and must never be subtracted from native offsets.
foreach ($value in @($FrontendFrameMs, $FrontendChatMs, $PageResponseEndMs, $PageDomContentLoadedMs,
    $PageFirstFrameMs, $PageEntryReadyMs, $NativePageStartMs, $NativePageFinishMs, $BuilderUiThreadCpuMs, $BuilderDesktopCpuMs)) {
  if ($value -lt -1 -or $value -gt 120000) { throw 'Startup diagnostic value is invalid' }
}
if ($BuilderSystemBusyPercent -lt -1 -or $BuilderSystemBusyPercent -gt 100) { throw 'Startup CPU percentage is invalid' }
if ($FrontendFrameMs -ge 0 -and $FrontendChatMs -ge 0 -and $FrontendChatMs -lt $FrontendFrameMs) {
  throw 'Native frontend markers are unordered'
}
$pageCount = @(@($PageResponseEndMs, $PageDomContentLoadedMs, $PageFirstFrameMs) | Where-Object { $_ -ge 0 }).Count
if ($pageCount -ne 0 -and ($pageCount -ne 3 -or $PageResponseEndMs -gt $PageDomContentLoadedMs -or $PageDomContentLoadedMs -gt $PageFirstFrameMs)) {
  throw 'WebView navigation markers are incomplete or unordered'
}
if ($PageEntryReadyMs -ge 0 -and ($pageCount -ne 3 -or $PageEntryReadyMs -lt $PageResponseEndMs -or $PageEntryReadyMs -gt $PageDomContentLoadedMs)) {
  throw 'WebView entry marker is unordered'
}
function DiagnosticValue([long]$value) {
  if ($value -lt 0) { return 'unavailable' }
  return [string]$value
}
function DiagnosticDelta([long]$first, [long]$second) {
  if ($first -lt 0 -or $second -lt 0) { return 'unavailable' }
  if ($second -lt $first) { return 'unordered' }
  return [string]($second - $first)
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
  DiagnosticDelta $byRole.renderer $HiddenWebviewMs
} else { 'unavailable' }
$warm = if ($WarmInputMs -ge 0) { [string]$WarmInputMs } else { 'unavailable' }
$postBuilder = [Math]::Max(0, $ColdInputMs - $HiddenWebviewMs)
Write-Output "WebView startup phase summary: cold_accessible_input_ms=$ColdInputMs hidden_builder_start_ms=$BuilderStartMs hidden_builder_complete_ms=$HiddenWebviewMs hidden_builder_duration_ms=$($HiddenWebviewMs - $BuilderStartMs) post_builder_to_input_ms=$postBuilder warm_accessible_input_ms=$warm browser_to_gpu_ms=$browserToGpu gpu_to_renderer_ms=$gpuToRenderer renderer_to_builder_complete_ms=$rendererToBuilder backend_spawn_ms=$BackendSpawnMs"
Write-Output "Native startup markers: frontend_frame_ms=$(DiagnosticValue $FrontendFrameMs) frontend_chat_ms=$(DiagnosticValue $FrontendChatMs) builder_to_frontend_frame_ms=$(DiagnosticDelta $HiddenWebviewMs $FrontendFrameMs) frontend_frame_to_chat_ms=$(DiagnosticDelta $FrontendFrameMs $FrontendChatMs)"
Write-Output "Native page load: start_ms=$(DiagnosticValue $NativePageStartMs) finish_ms=$(DiagnosticValue $NativePageFinishMs) load_duration_ms=$(DiagnosticDelta $NativePageStartMs $NativePageFinishMs) builder_to_page_finish_ms=$(DiagnosticDelta $HiddenWebviewMs $NativePageFinishMs)"
Write-Output "WebView navigation timings: response_end_ms=$(DiagnosticValue $PageResponseEndMs) dom_content_loaded_ms=$(DiagnosticValue $PageDomContentLoadedMs) first_frame_ms=$(DiagnosticValue $PageFirstFrameMs) response_to_dom_ms=$(DiagnosticDelta $PageResponseEndMs $PageDomContentLoadedMs) dom_to_frame_ms=$(DiagnosticDelta $PageDomContentLoadedMs $PageFirstFrameMs)"
Write-Output "WebView entry timing: entry_ready_ms=$(DiagnosticValue $PageEntryReadyMs) response_to_entry_ms=$(DiagnosticDelta $PageResponseEndMs $PageEntryReadyMs) entry_to_frame_ms=$(DiagnosticDelta $PageEntryReadyMs $PageFirstFrameMs)"
Write-Output "Builder CPU sample: ui_thread_ms=$(DiagnosticValue $BuilderUiThreadCpuMs) desktop_process_ms=$(DiagnosticValue $BuilderDesktopCpuMs) system_busy_percent=$(DiagnosticValue $BuilderSystemBusyPercent) (system-wide; excludes WebView child CPU)"
Write-Output 'WebView phase offsets are observations, not a causal attribution to WebView, packaging, antivirus or the runner; cold and warm use the unchanged installed-app accessible-input probes.'
