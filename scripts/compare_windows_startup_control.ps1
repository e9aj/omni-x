function Read-OmnixWebViewPhaseMarker {
  param([Parameter(Mandatory)][string[]]$Lines, [Parameter(Mandatory)][long]$BuilderMs)
  $markers = @($Lines | Where-Object { $_ -like 'control_environment_ms=*' })
  if ($markers.Count -ne 1 -or $markers[0] -notmatch '^control_environment_ms=([0-9]{1,6}) post_environment_builder_ms=([0-9]{1,6})$') {
    throw 'WebView phase marker is missing or invalid'
  }
  $environment = [long]$Matches[1]
  $postEnvironment = [long]$Matches[2]
  if ($BuilderMs -lt 0 -or $BuilderMs -gt 90000 -or $environment + $postEnvironment -gt $BuilderMs) {
    throw 'WebView phase timing exceeds the builder duration'
  }
  [pscustomobject]@{ environment_ms = $environment; post_environment_builder_ms = $postEnvironment }
}

function Get-OmnixWebViewThreadComparison {
  param([Parameter(Mandatory)][object[]]$Samples)
  if ($Samples.Count -ne 12) { throw 'WebView thread comparison requires twelve samples' }
  $indexed = @{}
  foreach ($sample in $Samples) {
    if ([string]$sample.round -notmatch '^[1-3]$' -or $sample.mode -notin @('inline', 'background') -or
        $sample.label -notin @('first-process-fresh-udf', 'second-process-same-udf') -or
        [string]$sample.input -notmatch '^[0-9]{1,6}$' -or [long]$sample.input -gt 90000 -or
        [string]$sample.builder -notmatch '^[0-9]{1,6}$' -or [long]$sample.builder -gt 90000) {
      throw 'WebView thread comparison sample is invalid'
    }
    $key = "$($sample.round):$($sample.mode):$($sample.label)"
    if ($indexed.ContainsKey($key)) { throw 'WebView thread comparison has duplicate samples' }
    $indexed[$key] = [long]$sample.input
  }
  foreach ($label in @('first-process-fresh-udf', 'second-process-same-udf')) {
    $inline = @(1..3 | ForEach-Object { $indexed["${_}:inline:$label"] } | Sort-Object)
    $background = @(1..3 | ForEach-Object { $indexed["${_}:background:$label"] } | Sort-Object)
    [pscustomobject]@{ label = $label; inline = $inline[1]; background = $background[1]; delta = $background[1] - $inline[1] }
  }
}

function Get-OmnixBackendOverlapComparison {
  param([Parameter(Mandatory)][object[]]$Samples)
  if ($Samples.Count -ne 6) { throw 'Backend overlap comparison requires six samples' }
  $indexed = @{}
  foreach ($sample in $Samples) {
    if ([string]$sample.round -notmatch '^[1-3]$' -or $sample.mode -notin @('idle', 'overlap') -or
        $sample.label -ne 'first-process-fresh-udf' -or
        [string]$sample.input -notmatch '^[0-9]{1,6}$' -or [long]$sample.input -gt 90000 -or
        [string]$sample.builder -notmatch '^[0-9]{1,6}$' -or [long]$sample.builder -gt 90000) {
      throw 'Backend overlap comparison sample is invalid'
    }
    if ($sample.mode -eq 'overlap' -and (
        [string]$sample.backend_launch_lead -notmatch '^[0-9]{1,6}$' -or
        [long]$sample.backend_launch_lead -gt 2000)) {
      throw 'Backend launch lead exceeded the comparison bound'
    }
    if ($sample.mode -eq 'idle' -and $null -ne $sample.backend_launch_lead) {
      throw 'Idle sample unexpectedly contains a backend launch'
    }
    $key = "$($sample.round):$($sample.mode)"
    if ($indexed.ContainsKey($key)) { throw 'Backend overlap comparison has duplicate samples' }
    $indexed[$key] = $sample
  }
  $values = @{}
  foreach ($mode in @('idle', 'overlap')) {
    $inputs = @(); $builders = @()
    foreach ($round in 1..3) {
      $sample = $indexed["${round}:$mode"]
      if (-not $sample) { throw 'Backend overlap comparison pair is missing' }
      $inputs += [long]$sample.input
      $builders += [long]$sample.builder
    }
    $values[$mode] = @{ input = @($inputs | Sort-Object)[1]; builder = @($builders | Sort-Object)[1] }
  }
  [pscustomobject]@{
    idle_input = $values.idle.input; overlap_input = $values.overlap.input
    input_delta = $values.overlap.input - $values.idle.input
    idle_builder = $values.idle.builder; overlap_builder = $values.overlap.builder
  }
}

function Get-OmnixStartupComparison {
  param([Parameter(Mandatory)][object[]]$Product, [Parameter(Mandatory)][object[]]$Control)

  function Read-Milliseconds($value, [bool]$allowMissing) {
    if ($allowMissing -and [string]$value -eq 'unavailable') { return $null }
    if ([string]$value -notmatch '^[0-9]{1,6}$') { throw 'Startup comparison timing is invalid' }
    $number = [long]$value
    if ($number -gt 90000) { throw 'Startup comparison timing exceeds its bound' }
    return $number
  }
  function Index-Samples([object[]]$samples, [bool]$isControl) {
    if ($samples.Count -ne 6) { throw 'Startup comparison requires all six fixed samples' }
    $indexed = @{}
    foreach ($sample in $samples) {
      if ([string]$sample.round -notmatch '^[1-3]$') { throw 'Startup comparison round is invalid' }
      $label = if ($isControl) { $sample.label } else { $sample.sample }
      if ($label -notin @('first-process-fresh-udf', 'second-process-same-udf')) { throw 'Startup comparison label is invalid' }
      $key = "$($sample.round):$label"
      if ($indexed.ContainsKey($key)) { throw 'Startup comparison has duplicate samples' }
      $inputValue = if ($isControl) { $sample.input } else { $sample.input_ms }
      $builderValue = if ($isControl) { $sample.builder } else { $sample.hidden_builder_ms }
      $indexed[$key] = @{
        input = Read-Milliseconds $inputValue $false
        builder = Read-Milliseconds $builderValue (-not $isControl)
      }
    }
    return $indexed
  }
  $productIndex = Index-Samples $Product $false
  $controlIndex = Index-Samples $Control $true
  foreach ($label in @('first-process-fresh-udf', 'second-process-same-udf')) {
    $productInputs = @(); $controlInputs = @(); $productBuilders = @(); $controlBuilders = @()
    foreach ($round in 1..3) {
      $key = "${round}:$label"
      if (-not $productIndex.ContainsKey($key) -or -not $controlIndex.ContainsKey($key)) { throw 'Startup comparison pair is missing' }
      $productInputs += $productIndex[$key].input
      $controlInputs += $controlIndex[$key].input
      $productBuilders += $productIndex[$key].builder
      $controlBuilders += $controlIndex[$key].builder
    }
    $productInput = @($productInputs | Sort-Object)[1]
    $controlInput = @($controlInputs | Sort-Object)[1]
    $controlBuilder = @($controlBuilders | Sort-Object)[1]
    $productBuilder = if ($productBuilders.Count -eq 3 -and $productBuilders -notcontains $null) {
      @($productBuilders | Sort-Object)[1]
    } else { $null }
    [pscustomobject]@{
      sample = $label
      product_input_ms = $productInput
      control_input_ms = $controlInput
      input_delta_ms = $productInput - $controlInput
      product_builder_ms = $productBuilder
      control_builder_ms = $controlBuilder
      builder_delta_ms = if ($null -ne $productBuilder) { $productBuilder - $controlBuilder } else { $null }
    }
  }
}
