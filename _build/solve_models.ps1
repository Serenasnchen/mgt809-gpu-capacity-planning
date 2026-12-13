param(
  [Parameter(Mandatory = $true)][string]$InFile,
  [Parameter(Mandatory = $true)][string]$OutFile,
  [string]$Mode = "full",     # full = solve + exports ; attach = attach models, solve LP/CPM for reports only
  [string]$Steps = "grg,milp,lp,maxmin,sourcing,reactive,cpm,export"   # full mode: run in stages, one Excel process each
)
# Attaches a Solver model to every optimization sheet (saved in the workbook), solves it,
# writes reports and exports the data that R/03_simulation.R needs.
# NOTE: Solver shows a hidden "continue?" dialog if a time/iteration limit is reached, so all
# limits are set high and models are sized to finish by their optimality tolerance.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Utf8 = New-Object System.Text.UTF8Encoding $false
$LogFile = "$Root\_build\solve_log.txt"
function Log($m) { $line = (Get-Date).ToString("HH:mm:ss") + " " + $m; try { Add-Content -Path $LogFile -Value $line -Encoding UTF8 } catch {}; Write-Host $line }
Log "=== start $Mode $InFile"

$xl = New-Object -ComObject Excel.Application
$xl.Visible = $false
$xl.DisplayAlerts = $false
$wb = $null
try {
  $wb = $xl.Workbooks.Open($InFile)
  $null = $xl.Workbooks.Open($xl.LibraryPath + "\SOLVER\SOLVER.XLAM")
  $wb.Activate()
  $xl.CalculateFull()

  function WS($n) { return $wb.Worksheets.Item($n) }
  function DefModel($sheet, $obj, $typ, $vars, $eng, $cons, $opts) {
    $ws = WS $sheet; $ws.Activate()
    $desc = @{1 = "GRG Nonlinear"; 2 = "Simplex LP"; 3 = "Evolutionary" }[[int]$eng]
    $null = $xl.Run("Solver.xlam!SolverReset")
    $null = $xl.Run("Solver.xlam!SolverOk", [string]$obj, [int]$typ, 0, [string]$vars, [int]$eng, [string]$desc)
    foreach ($c in $cons) { $null = $xl.Run("Solver.xlam!SolverAdd", [string]$c[0], [int]$c[1], [string]$c[2]) }
    foreach ($k in $opts.Keys) {
      try { $ws.Names.Item([string]$k).Delete() } catch {}
      $null = $ws.Names.Add([string]$k, [string]("=" + $opts[$k]))
    }
  }
  function Solve($sheet, [int[]]$reports) {
    $ws = WS $sheet; $ws.Activate()
    $t0 = Get-Date
    $r = $xl.Run("Solver.xlam!SolverSolve", $true)
    if ($reports) { $null = $xl.Run("Solver.xlam!SolverFinish", 1, [object[]]$reports) }
    else { $null = $xl.Run("Solver.xlam!SolverFinish", 1) }
    $xl.Calculate()
    Log ("solved {0}: code {1} in {2:n1}s" -f $sheet, $r, ((Get-Date) - $t0).TotalSeconds)
    return $r
  }
  function V($sheet, $addr) { return (WS $sheet).Range($addr).Value2 }
  function SetV($sheet, $addr, $v) { (WS $sheet).Range($addr).Value2 = [double]$v }
  function ReadRange($sheet, $addr) {
    $h = [ordered]@{}
    foreach ($c in (WS $sheet).Range($addr).Cells) { $h[$c.Address($false, $false)] = $c.Value2 }
    return $h
  }

  $MILP = [ordered]@{ solver_tol = "0.001"; solver_tim = "3600"; solver_itr = "32767"; solver_neg = "1"; solver_rlx = "2"; solver_scl = "1" }
  $LP = [ordered]@{ solver_tim = "3600"; solver_itr = "32767"; solver_neg = "1"; solver_scl = "1" }

  # ---------------------------------------------------------------- model definitions
  $defs = [ordered]@{}
  $defs["Buffer_GRG"] = @('$K$33', 2, '$E$9:$E$32', 1, @(
      @('$H$33', 1, '$O$4'), @('$E$9:$E$32', 3, '-0.1'), @('$E$9:$E$32', 1, '0.3')),
    [ordered]@{ solver_msl = "2"; solver_neg = "2"; solver_cvg = "0.0001"; solver_drv = "2"; solver_tim = "3600"; solver_itr = "32767"; solver_pre = "0.000001"; solver_scl = "1"; solver_ssz = "20"; solver_rsd = "809"; solver_rbv = "2" })
  $planCons = @(
      @('$D$12:$D$35', 1, '$E$12:$E$35'), @('$F$12:$F$35', 3, '$G$12:$G$35'), @('$H$12:$H$35', 3, '$F$12:$F$35'),
      @('$C$12:$C$35', 1, '$J$12:$J$35'), @('$I$12:$I$35', 1, '$K$12:$K$35'), @('$F$36', 1, '$F$38'))
  $defs["Plan_MILP"] = @('$M$36', 2, '$C$12:$D$35,$F$12:$F$35', 2, ($planCons + , @('$D$12:$D$35', 4, 'integer')), $MILP)
  $defs["LP_Shadow"] = @('$M$36', 2, '$C$12:$D$35,$F$12:$F$35', 2, $planCons, $LP)
  $mmCommon = @(@('$D$14:$D$37', 1, '$E$14:$E$37'), @('$C$14:$C$37', 1, '$I$14:$I$37'), @('$H$14:$H$37', 1, '$J$14:$J$37'),
                @('$L$38', 1, '$C$9'), @('$D$14:$D$37', 4, 'integer'))
  $defs["MaxMin_alt"] = @('$N$38', 2, '$C$14:$D$37,$N$14:$N$37', 2, ($mmCommon + , @('$N$14:$N$37', 3, '$O$14:$O$37')), $MILP)
  $defs["MaxMin"] = @('$C$10', 1, '$C$10,$C$14:$D$37', 2, ($mmCommon + @(@('$F$14:$F$37', 3, '0'), @('$C$10', 1, '1'))), $MILP)
  $defs["Sourcing"] = @('$H$12', 2, '$H$4:$H$5,$D$22:$E$45,$G$22:$H$45', 2, @(
      @('$I$22:$I$45', 3, '$B$22:$B$45'), @('$H$22:$H$45', 1, '$J$22:$J$45'), @('$G$22:$G$45', 1, '$K$22:$K$45'),
      @('$L$22:$L$45', 1, '$M$22:$M$45'), @('$D$22:$D$45', 1, '$N$22:$N$45'), @('$E$22:$E$45', 1, '$F$22:$F$45'),
      @('$H$46', 1, '$H$48'), @('$H$6', 1, '0'), @('$H$7', 3, '0'), @('$H$4', 5, 'binary'), @('$H$5', 4, 'integer'),
      @('$E$22:$E$45', 4, 'integer')), $MILP)
  $defs["Reactive_Evo"] = @('$O$5', 2, '$C$11:$C$13', 3, @(
      @('$O$8', 3, '$C$8'), @('$C$11', 1, '0.6'), @('$C$12', 1, '1'), @('$C$13', 1, '0.5'), @('$C$11:$C$13', 3, '0')),
    [ordered]@{ solver_ssz = "60"; solver_rsd = "809"; solver_mrt = "0.1"; solver_tim = "3000"; solver_mni = "30"; solver_rbv = "1"; solver_neg = "1"; solver_cvg = "0.0001"; solver_pre = "0.000001"; solver_itr = "32767" })
  $defs["Startup_CPM"] = @('$C$28', 2, '$H$8:$H$14,$J$8:$J$14', 2, @(
      @('$C$19:$C$25', 3, '$D$19:$D$25'), @('$C$27', 1, '$C$4'), @('$H$8:$H$14', 1, '$F$8:$F$14')), $LP)
  function DefineByKey($key, $sheet) { $d = $defs[$key]; DefModel $sheet $d[0] $d[1] $d[2] $d[3] $d[4] $d[5] }

  function RenameReport($newName) {
    foreach ($s in $wb.Worksheets) {
      if ($s.Name -like "*报告*" -or $s.Name -like "Sensitivity Report*") { $s.Name = $newName; return $s }
    }
    return $null
  }
  $tr = @{ "敏感性报告" = "Sensitivity Report"; "工作表" = "Worksheet"; "报告的建立" = "Report created"; "可变单元格" = "Variable Cells";
           "约束" = "Constraints"; "单元格" = "Cell"; "名称" = "Name"; "终值" = "Final Value"; "递减成本" = "Reduced Cost";
           "目标式系数" = "Objective Coefficient"; "允许的增量" = "Allowable Increase"; "允许的减量" = "Allowable Decrease";
           "阴影价格" = "Shadow Price"; "约束限制值" = "Constraint R.H. Side"; "终" = "Final"; "值" = "Value"; "递减" = "Reduced";
           "成本" = "Cost"; "目标式" = "Objective"; "系数" = "Coefficient"; "允许的" = "Allowable"; "增量" = "Increase";
           "减量" = "Decrease"; "阴影" = "Shadow"; "价格" = "Price"; "限制值" = "R.H. Side" }
  function TranslateReport($s) {
    if ($null -eq $s) { Log "WARNING: no report sheet"; return [string[]]@("none") }
    $ur = $s.UsedRange
    foreach ($c in $ur.Cells) {
      $v = $c.Value2
      if ($v -is [string] -and $v -match "[一-鿿]") {
        $nv = $v
        foreach ($k in ($tr.Keys | Sort-Object { - $_.Length })) { $nv = $nv.Replace($k, $tr[$k]) }
        $c.Value2 = $nv
      }
    }
    $out = New-Object System.Collections.Generic.List[string]
    $nr = $ur.Rows.Count; $nc = $ur.Columns.Count; $r0 = $ur.Row; $c0 = $ur.Column
    for ($i = 0; $i -lt $nr; $i++) {
      $cells = @()
      for ($j = 0; $j -lt $nc; $j++) { $cells += , ([string]$s.Cells.Item($r0 + $i, $c0 + $j).Value2) }
      $out.Add(($cells -join "`t"))
    }
    $s.Columns.AutoFit() | Out-Null
    return [string[]]$out
  }

  $St = $Steps -split "[,; ]+"
  $ExtraFile = "$Root\_build\excel_extra_solver.json"
  $extra = [ordered]@{}
  if ($Mode -eq "full" -and -not ($St -contains "grg") -and (Test-Path $ExtraFile)) {
    $o = Get-Content $ExtraFile -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($p in $o.PSObject.Properties) { $extra[$p.Name] = $p.Value }
  }
  if ($Mode -eq "full" -and $St -contains "grg") {
    # GRG from three starting points (a manual multi-start: the problem is convex, so all should agree)
    DefineByKey "Buffer_GRG" "Buffer_GRG"
    $starts = @()
    foreach ($s0 in @(0.3, -0.1, 0.0)) {
      SetV "Buffer_GRG" "E9:E32" $s0
      $code = Solve "Buffer_GRG"
      $starts += [ordered]@{ start = $s0; objective = (V "Buffer_GRG" "K33"); avg_buffer = (V "Buffer_GRG" "O6"); coverage = (V "Buffer_GRG" "O5"); code = $code }
      Log ("  GRG from {0}: obj {1:n4} avg buffer {2:p3}" -f $s0, (V "Buffer_GRG" "K33"), (V "Buffer_GRG" "O6"))
    }
    $extra["grg_starts"] = $starts
  }
  if ($Mode -eq "full" -and $St -contains "milp") {
    DefineByKey "Plan_MILP" "Plan_MILP"; $null = Solve "Plan_MILP"
    Log ("MILP cost {0:n2} worst {1:p2} cov {2:p3}" -f (V "Plan_MILP" "M36"), (V "Plan_MILP" "R8"), (V "Plan_MILP" "R7"))
  }
  if ($Mode -eq "attach") {
    # pass 2: decision values were written by build_workbook.py; only attach the saved models
    foreach ($k in @("Buffer_GRG", "Plan_MILP", "Sourcing", "Reactive_Evo")) { DefineByKey $k $k }
    DefineByKey "MaxMin" "MaxMin"
    Log "models attached"
  }
  if ($Mode -eq "attach" -or $St -contains "lp") {
    DefineByKey "LP_Shadow" "LP_Shadow"; $null = Solve "LP_Shadow" @(2)
    $rows = TranslateReport (RenameReport "LP_Sensitivity_Report")
    [System.IO.File]::WriteAllLines("$Root\_build\lp_report.tsv", $rows, $Utf8)
    Log ("LP cost {0:n2}" -f (V "LP_Shadow" "M36"))
  }
  if ($Mode -eq "full" -and $St -contains "maxmin") {
    # The 'minimize total shortfall' alternative is solved exactly in maxmin_highs.py (Excel's B&B stalls on it).
    SetV "MaxMin" "N14:N37" 0
    DefineByKey "MaxMin" "MaxMin"; $null = Solve "MaxMin"
    Log ("MaxMin: m {0:p2} cost {1:n2} budget {2:n2}" -f (V "MaxMin" "C10"), (V "MaxMin" "L38"), (V "MaxMin" "C9"))
  }
  if ($Mode -eq "full" -and $St -contains "sourcing") {
    DefineByKey "Sourcing" "Sourcing"; $null = Solve "Sourcing"
    Log ("Sourcing: w {0} R {1} total {2:n2}" -f (V "Sourcing" "H4"), (V "Sourcing" "H5"), (V "Sourcing" "H12"))
  }
  if ($Mode -eq "full" -and $St -contains "reactive") {
    SetV "Reactive_Evo" "C11" 0.2; SetV "Reactive_Evo" "C12" 0.5; SetV "Reactive_Evo" "C13" 0.2
    DefineByKey "Reactive_Evo" "Reactive_Evo"; $null = Solve "Reactive_Evo"
    Log ("Reactive: h {0:n3} g {1:n3} d {2:n3} cost {3:n0} cov {4:p3}" -f (V "Reactive_Evo" "C11"), (V "Reactive_Evo" "C12"), (V "Reactive_Evo" "C13"), (V "Reactive_Evo" "O5"), (V "Reactive_Evo" "O8"))
  }
  if ($Mode -eq "attach" -or $St -contains "cpm") {
    DefineByKey "Startup_CPM" "Startup_CPM"; $null = Solve "Startup_CPM" @(2)
    $rows = TranslateReport (RenameReport "CPM_Sensitivity_Report")
    [System.IO.File]::WriteAllLines("$Root\_build\cpm_report.tsv", $rows, $Utf8)
    Log ("CPM: cost/start {0:n2} time {1:n1}" -f (V "Startup_CPM" "C28"), (V "Startup_CPM" "C27"))
  }

  if ($Mode -eq "full" -and $St -contains "export") {
    $pf = New-Object System.Collections.Generic.List[string]
    $pf.Add("hour,forecast,sd_total,sd_hour,buffer,demand_plan,x,y")
    for ($h = 0; $h -lt 24; $h++) {
      $pf.Add(('{0},{1},{2},{3},{4},{5},{6},{7}' -f $h, (V "Buffer_GRG" ("B" + (9 + $h))), (V "Buffer_GRG" ("C" + (9 + $h))), (V "Forecast" ("Y" + (8 + $h))), (V "Buffer_GRG" ("E" + (9 + $h))), (V "Plan_MILP" ("B" + (12 + $h))), (V "Plan_MILP" ("D" + (12 + $h))), (V "Plan_MILP" ("C" + (12 + $h)))))
    }
    [System.IO.File]::WriteAllLines("$Root\data\plan_from_excel.csv", [string[]]$pf, $Utf8)
    $mi = New-Object System.Collections.Generic.List[string]
    $mi.Add("name,value")
    foreach ($n in $wb.Names) {
      if ($n.Name -notmatch "!" -and $n.Name -notmatch "^_") {
        try { $mi.Add(('{0},{1}' -f $n.Name, $n.RefersToRange.Value2)) } catch {}
      }
    }
    [System.IO.File]::WriteAllLines("$Root\data\model_inputs.csv", [string[]]$mi, $Utf8)
    $sol = [ordered]@{}
    $sol["Buffer_GRG"] = ReadRange "Buffer_GRG" "E9:E32"
    $p = ReadRange "Plan_MILP" "C12:D35"; foreach ($k in (ReadRange "Plan_MILP" "F12:F35").GetEnumerator()) { $p[$k.Key] = $k.Value }; $sol["Plan_MILP"] = $p
    $p = ReadRange "LP_Shadow" "C12:D35"; foreach ($k in (ReadRange "LP_Shadow" "F12:F35").GetEnumerator()) { $p[$k.Key] = $k.Value }; $sol["LP_Shadow"] = $p
    $p = ReadRange "MaxMin" "C14:D37"; $p["C10"] = (V "MaxMin" "C10"); $sol["MaxMin"] = $p
    $p = ReadRange "Sourcing" "D22:E45"; foreach ($k in (ReadRange "Sourcing" "G22:H45").GetEnumerator()) { $p[$k.Key] = $k.Value }
    $p["H4"] = (V "Sourcing" "H4"); $p["H5"] = (V "Sourcing" "H5"); $sol["Sourcing"] = $p
    $sol["Reactive_Evo"] = ReadRange "Reactive_Evo" "C11:C13"
    $p = ReadRange "Startup_CPM" "H8:H14"; foreach ($k in (ReadRange "Startup_CPM" "J8:J14").GetEnumerator()) { $p[$k.Key] = $k.Value }; $sol["Startup_CPM"] = $p
    [System.IO.File]::WriteAllText("$Root\_build\solutions.json", ($sol | ConvertTo-Json -Depth 5), $Utf8)
    [System.IO.File]::WriteAllText("$Root\_build\excel_extra_solver.json", ($extra | ConvertTo-Json -Depth 5), $Utf8)
    Log "exports written"
  }

  foreach ($s in $wb.Worksheets) {
    foreach ($n in $s.Names) {
      if ($n.RefersTo -eq '="整数"') { $n.RefersTo = '="integer"' }
      if ($n.RefersTo -eq '="二进制"') { $n.RefersTo = '="binary"' }
    }
  }
  foreach ($nm in @("LP_Sensitivity_Report", "CPM_Sensitivity_Report")) {
    try { $s = $wb.Worksheets.Item($nm); $s.Move([Type]::Missing, $wb.Worksheets.Item($wb.Worksheets.Count)) } catch {}
  }
  if ($Mode -eq "full") { [System.IO.File]::WriteAllText($ExtraFile, ($extra | ConvertTo-Json -Depth 5), $Utf8) }
  $xl.CalculateFull()
  (WS "Dashboard").Activate()
  $wb.SaveAs($OutFile, 51)
  Log "saved $OutFile"
}
catch { Log ("ERROR: " + $_.Exception.Message); throw }
finally {
  if ($wb) { $wb.Close($false) }
  $xl.Quit()
  [System.Runtime.Interopservices.Marshal]::ReleaseComObject($xl) | Out-Null
}
