$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
. (Join-Path $PSScriptRoot 'windows_profile_export_diagnostic.ps1')

$leaf = [pscustomobject]@{ Id = 3; First = $null; Next = $null }
$secondNode = [pscustomobject]@{ Id = 2; First = $null; Next = $null }
$firstNode = [pscustomobject]@{ Id = 1; First = $leaf; Next = $secondNode }
$root = [pscustomobject]@{ First = $firstNode }
$firstChild = { param($node) $node.First }
$nextSibling = { param($node) $node.Next }
$rawNodes = @(Get-OmnixBoundedRawDescendants $root $firstChild $nextSibling 3)
if (($rawNodes.Id -join ',') -ne '1,2,3') { throw 'Raw filename tree traversal failed' }
$limited = $false
try { [void](Get-OmnixBoundedRawDescendants $root $firstChild $nextSibling 2) } catch { $limited = $true }
if (-not $limited) { throw 'Incomplete raw filename tree was accepted' }
$secondNode.Next = $firstNode
$cycle = $false
try { [void](Get-OmnixBoundedRawDescendants $root $firstChild $nextSibling 5) } catch { $cycle = $true }
if (-not $cycle) { throw 'Cyclic raw filename tree was accepted' }
Write-Host 'Bounded raw filename tree checks passed'

function New-FilenameEdit($id, $enabled = $true, $readOnly = $false, $password = $false, $label = '') {
  $edit = [pscustomobject]@{
    Id = $id; ReadOnly = $readOnly
    Current = [pscustomobject]@{ IsEnabled = $enabled; IsOffscreen = $false; IsPassword = $password; ControlType = [System.Windows.Automation.ControlType]::Edit; Name = ''; LabeledBy = if ($label) { [pscustomobject]@{ Current = [pscustomobject]@{ Name = $label } } } else { $null } }
  }
  $edit | Add-Member ScriptMethod GetRuntimeId { return @(1, $this.Id) }
  $edit | Add-Member ScriptMethod GetCurrentPattern { param($pattern) [pscustomobject]@{ Current = [pscustomobject]@{ IsReadOnly = $this.ReadOnly } } }
  return $edit
}

function New-FilenameDialog($direct, $combo, $named, $hosts = @(), $all = @()) {
  $dialog = [pscustomobject]@{ Direct = $direct; Combo = $combo; Named = $named; Hosts = $hosts; All = $all }
  $dialog | Add-Member ScriptMethod FindAll {
    param($scope, $condition)
    if ($condition -is [System.Windows.Automation.PropertyCondition]) {
      if ($condition.Value -eq 'FileNameControlHost') { return $this.Hosts }
      if ($condition.Value -eq '1148') { return $this.Combo }
      if ($condition.Value -eq '1152') { return $this.Direct }
      if ($condition.Value -eq [System.Windows.Automation.ControlType]::Edit.Id) { return $this.All }
      return @()
    }
    $parts = $condition.GetConditions()
    if ($parts[0].Value -eq '1152') { return $this.Direct }
    if ($parts[0].Value -eq '1148') { return $this.Combo }
    if ($parts[0].Value -eq 'File name:' -and $parts[1].Value -eq [System.Windows.Automation.ControlType]::Edit.Id) { return $this.Named }
    return @()
  }
  return $dialog
}

function New-FilenameHost($edits, $combos = @()) {
  $hostElement = [pscustomobject]@{ Edits = $edits; Combos = $combos; Current = [pscustomobject]@{ ControlType = [System.Windows.Automation.ControlType]::Pane } }
  $hostElement | Add-Member ScriptMethod FindAll {
    param($scope, $condition)
    if ($condition.Value -eq [System.Windows.Automation.ControlType]::Edit.Id) { return $this.Edits }
    if ($condition.Value -eq [System.Windows.Automation.ControlType]::ComboBox.Id) { return $this.Combos }
    return @()
  }
  return $hostElement
}

function New-FilenameCombo($edits, $id = 10, $writable = $false, $enabled = $true) {
  $combo = [pscustomobject]@{
    Edits = $edits; Id = $id; Writable = $writable
    Current = [pscustomobject]@{ IsEnabled = $enabled; IsOffscreen = $false; IsPassword = $false; ControlType = [System.Windows.Automation.ControlType]::ComboBox }
  }
  $combo | Add-Member ScriptMethod GetRuntimeId { return @(2, $this.Id) }
  $combo | Add-Member ScriptMethod GetCurrentPattern {
    param($pattern)
    if (-not $this.Writable) { throw 'Pattern unavailable' }
    return [pscustomobject]@{ Current = [pscustomobject]@{ IsReadOnly = $false } }
  }
  $combo | Add-Member ScriptMethod FindAll { param($scope, $condition) return $this.Edits }
  return $combo
}

$first = New-FilenameEdit 1
$second = New-FilenameEdit 2
$combo = New-FilenameCombo @($first)
if ((Get-OmnixDialogFilenameControl (New-FilenameDialog @($first) @($combo) @())).Id -ne 1) { throw 'Documented control or deduplication failed' }
$editableCombo = New-FilenameCombo @() 11 $true
if ((Get-OmnixDialogFilenameControl (New-FilenameDialog @() @($editableCombo) @())).Id -ne 11) { throw 'Editable combo without edit child failed' }
$nestedCombo = New-FilenameCombo @($first) 12 $true
if ((Get-OmnixDialogFilenameControl (New-FilenameDialog @($first) @($nestedCombo) @())).Id -ne 12) { throw 'Editable combo was counted with its child' }
if ((Get-OmnixDialogFilenameControl (New-FilenameDialog @() @() @($second))).Id -ne 2) { throw 'Named edit fallback failed' }
$hostElement = New-FilenameHost @($first) @($editableCombo)
if ((Get-OmnixDialogFilenameControl (New-FilenameDialog @($second) @() @() @($hostElement))).Id -ne 1) { throw 'Filename host edit failed' }
$comboHost = New-FilenameHost @() @($editableCombo)
if ((Get-OmnixDialogFilenameControl (New-FilenameDialog @() @() @() @($comboHost))).Id -ne 11) { throw 'Filename host combo failed' }
$labelledEdit = New-FilenameEdit 14 $true $false $false 'File name'
$unrelatedEdit = New-FilenameEdit 15 $true $false $false 'Search'
if ((Get-OmnixDialogFilenameControl (New-FilenameDialog @() @() @() @() @($labelledEdit, $unrelatedEdit))).Id -ne 14) { throw 'Label association failed' }
foreach ($dialog in @(
  (New-FilenameDialog @($first, $second) @() @()),
  (New-FilenameDialog @() @($editableCombo, $nestedCombo) @()),
  (New-FilenameDialog @() @((New-FilenameCombo @() 13 $true $false)) @()),
  (New-FilenameDialog @((New-FilenameEdit 5 $true $false $true)) @() @()),
  (New-FilenameDialog @() @() @() @($hostElement, $comboHost)),
  (New-FilenameDialog @() @() @() @((New-FilenameHost @($first, $second)))),
  (New-FilenameDialog @($first) @() @() @((New-FilenameHost @()))),
  (New-FilenameDialog @() @() @() @() @($labelledEdit, (New-FilenameEdit 16 $true $false $false 'File name:'))),
  (New-FilenameDialog @() @() @() @() @($unrelatedEdit)),
  (New-FilenameDialog @((New-FilenameEdit 3 $false), (New-FilenameEdit 4 $true $true)) @() @()),
  (New-FilenameDialog @() @() @())
)) {
  $rejected = $false
  try { [void](Get-OmnixDialogFilenameControl $dialog) } catch { $rejected = $true }
  if (-not $rejected) { throw 'Ambiguous or unavailable filename control was accepted' }
}
Write-Host 'Owned dialog filename selection checks passed'

if (-not ('OmnixOwnedDialogFilename' -as [type])) {
  Add-Type -Path (Join-Path $PSScriptRoot 'OmnixOwnedDialogFilename.cs')
}
if (-not [OmnixOwnedDialogFilename]::IsFilenameControl(1152, 0, '')) { throw 'Documented edt1 rejected' }
if (-not [OmnixOwnedDialogFilename]::IsFilenameControl(1001, 1148, 'ComboBox')) { throw 'Filename combo edit rejected' }
if (-not [OmnixOwnedDialogFilename]::IsFilenameControl(1001, 1148, 'ComboBoxEx32')) { throw 'Nested filename combo rejected' }
if ([OmnixOwnedDialogFilename]::IsFilenameControl(1001, 1148, 'Other') -or
    [OmnixOwnedDialogFilename]::IsFilenameControl(1001, 1153, 'ComboBox') -or
    [OmnixOwnedDialogFilename]::SetVerified([IntPtr]::Zero, [IntPtr]::Zero, 'Save', 'synthetic.json') -ne 'dialog_identity' -or
    [OmnixOwnedDialogFilename]::SetVerified([IntPtr]::Zero, [IntPtr]::Zero, 'Save', '') -ne 'invalid_value') {
  throw 'Unrelated or unowned native control accepted'
}
Write-Host 'Native filename identity checks passed'
