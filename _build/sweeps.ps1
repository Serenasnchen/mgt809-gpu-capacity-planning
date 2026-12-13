param(
  [Parameter(Mandatory = $true)][string]$InFile,    # a COPY of the solved workbook (not saved)
  [Parameter(Mandatory = $true)][string]$Group
)
# Re-solves a Solver model for a list of input values and writes one CSV per group.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Utf8 = New-Object System.Text.UTF8Encoding $false
$LogFile = "$Root\_build\solve_log.txt"
function Log($m) { $line = (Get-Date).ToString("HH:mm:ss") + " [sweep $Group] " + $m; try { Add-Content -Path $LogFile -Value $line -Encoding UTF8 } catch {}; Write-Host $line }

$xl = New-Object -ComObject Excel.Application
$xl.Visible = $false; $xl.DisplayAlerts = $false
$wb = $null
$rows = New-Object System.Collections.Generic.List[string]
try {
  $wb = $xl.Workbooks.Open($InFile)
  $null = $xl.Workbooks.Open($xl.LibraryPath + "\SOLVER\SOLVER.XLAM")
  $wb.Activate(); $xl.CalculateFull()
  function WS($n) { return $wb.Worksheets.Item($n) }
  function V($sheet, $addr) { return (WS $sheet).Range($addr).Value2 }
  function NameCell($n) { return $wb.Names.Item($n).RefersToRange }
  function Solve($sheet) {
    (WS $sheet).Activate()
    $r = $xl.Run("Solver.xlam!SolverSolve", $true); $null = $xl.Run("Solver.xlam!SolverFinish", 1); $xl.Calculate()
    return $r
  }
  function PlanRow($sweep, $setting) {
    $code = Solve "Plan_MILP"
    $script:rows.Add(('{0},{1},{2},{3},{4},{5},{6},{7}' -f $sweep, $setting, (V "Plan_MILP" "M36"), (V "Plan_MILP" "R8"), (V "Plan_MILP" "R7"), (V "Plan_MILP" "R10"), (V "Plan_MILP" "R11"), $code))
    [System.IO.File]::WriteAllLines("$Root\_build\sweep_$Group.csv", [string[]]$script:rows, $Utf8)
    Log "$setting -> code $code cost $(V 'Plan_MILP' 'M36')"
  }
  function SrcRow($sweep, $setting) {
    $code = Solve "Sourcing"
    $script:rows.Add(('{0},{1},{2},{3},{4},{5},{6},{7}' -f $sweep, $setting, (V "Sourcing" "H12"), (V "Sourcing" "S7"), (V "Sourcing" "H5"), (V "Sourcing" "H4"), (V "Sourcing" "G46"), $code))
    [System.IO.File]::WriteAllLines("$Root\_build\sweep_$Group.csv", [string[]]$script:rows, $Utf8)
    Log "$setting -> code $code cost $(V 'Sourcing' 'H12')"
  }
  function Sweep($name, $label, $values, $fn) {
    $c = NameCell $name
    foreach ($v in $values) { $c.Value2 = [double]$v; $xl.Calculate(); & $fn $label $v }
  }
  switch ($Group) {
    "cov"        { Sweep "CovTarget" "Daily coverage target" @(0.95, 0.97, 0.98, 0.99, 0.995, 0.999, 1.0) ${function:PlanRow} }
    "hourcap"    { Sweep "HourCap" "Hourly shortfall cap" @(1.0, 0.2, 0.1, 0.05, 0.03, 0.02, 0.01) ${function:PlanRow} }
    "maxstarts"  { Sweep "MaxStarts" "Max GPU starts per hour" @(3, 4, 5, 6, 8, 10, 20) ${function:PlanRow} }
    "warmup"     { Sweep "WarmUp" "Warm-up hours billed per start" @(0.25, 0.5, 1.0) ${function:PlanRow} }
    "throughput" {
      $c1 = NameCell "PrefillTPS"; $c2 = NameCell "DecodeTPS"; $o1 = $c1.Value2; $o2 = $c2.Value2
      foreach ($f in @(0.8, 0.9, 1.0, 1.1, 1.2)) { $c1.Value2 = $o1 * $f; $c2.Value2 = $o2 * $f; $xl.CalculateFull(); PlanRow "GPU throughput (x baseline)" $f }
    }
    "buffer" {
      $pb = New-Object System.Collections.Generic.List[string]
      $pb.Add("z,hour,buffer,demand_plan,x,y,cost,code")
      $sd = @(); foreach ($cc in (WS "Buffer_GRG").Range("C9:C32").Cells) { $sd += [double]$cc.Value2 }
      foreach ($z in @(0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0)) {
        for ($h = 0; $h -lt 24; $h++) { (WS "Buffer_GRG").Range("E" + (9 + $h)).Value2 = $z * $sd[$h] }
        $xl.Calculate()
        PlanRow "Safety buffer (z x forecast s.d.)" $z
        $code = $rows[$rows.Count - 1].Split(",")[-1]
        for ($h = 0; $h -lt 24; $h++) {
          $pb.Add(('{0},{1},{2},{3},{4},{5},{6},{7}' -f $z, $h, (V "Buffer_GRG" ("E" + (9 + $h))), (V "Plan_MILP" ("B" + (12 + $h))), (V "Plan_MILP" ("D" + (12 + $h))), (V "Plan_MILP" ("C" + (12 + $h))), (V "Plan_MILP" "M36"), $code))
        }
        [System.IO.File]::WriteAllLines("$Root\data\plans_by_buffer.csv", [string[]]$pb, $Utf8)
      }
      [System.IO.File]::WriteAllLines("$Root\data\plans_by_buffer.csv", [string[]]$pb, $Utf8)
    }
    "resprice"   { Sweep "PriceRes" "Reserved price ($/GPU-h)" @(1.5, 2.0, 2.25, 2.5, 2.75, 3.0) ${function:SrcRow} }
    "apiprice"   { Sweep "PriceAPI" "API overflow price ($/GPU-h)" @(4.5, 6, 9, 12, 18) ${function:SrcRow} }
  }
  [System.IO.File]::WriteAllLines("$Root\_build\sweep_$Group.csv", [string[]]$rows, $Utf8)
  Log "done"
}
catch { Log ("ERROR: " + $_.Exception.Message); [System.IO.File]::WriteAllLines("$Root\_build\sweep_$Group.csv", [string[]]$rows, $Utf8); throw }
finally {
  if ($wb) { $wb.Close($false) }
  $xl.Quit()
  [System.Runtime.Interopservices.Marshal]::ReleaseComObject($xl) | Out-Null
}
