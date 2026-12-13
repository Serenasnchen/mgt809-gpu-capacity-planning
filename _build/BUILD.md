# How the workbook was produced (optional)

You do not need this folder to use the model. Open `MGT809_GPU_Capacity_Model.xlsx` and press Solve on any sheet. This folder documents how the delivered file was built, so every number can be traced.

Requirements: Windows Excel with the Solver add-in, Python 3 with `numpy`, `scipy` and `openpyxl`, and R 4.x.

1. `R/01_clean_aggregate.R`: raw trace → `data/hourly_conv.csv`.
2. `python _build/build_workbook.py _build/pass1.xlsx`: writes all sheets with formulas. Decision cells start at 0.
3. `solve_models.ps1 -Mode full`, run in stages (`-Steps grg,milp,lp`, then `maxmin`, `sourcing`, `reactive`, `cpm,export`):
   - attaches and solves every Solver model;
   - writes `data/plan_from_excel.csv`, `data/model_inputs.csv`, `_build/solutions.json`, and the LP and CPM sensitivity reports.
4. `python _build/maxmin_highs.py`: solves the "minimize total shortfall" comparison for the MaxMin sheet exactly (Excel's branch-and-bound stalls on this degenerate objective). Because many plans tie, it solves in stages: minimum total shortfall, then the best worst hour among those plans, then the fewest hours below 93%; it also records the fewest bad hours over all tied plans. It re-checks the max-min optimum with starts and active GPUs both declared integer; Excel (active GPUs integer, fewest-starts tie-break in C11) gives the same worst hour. Declaring the starts integer in Excel too makes its branch-and-bound run 3+ minutes and stop within tolerance at 94.60%.
5. `sweeps.ps1 -Group <cov|hourcap|maxstarts|warmup|throughput|resprice|apiprice>`: re-solves Plan_MILP / Sourcing in Excel for each input value.
6. `python _build/plans_by_buffer_highs.py`: computes the plans for each buffer level z (0 to 2.5 in steps of 0.125; the Sensitivity sheet shows the main values) and writes `data/plans_by_buffer_meta.csv` with the inputs used, so R/03 can warn when they are out of date. These are the same model as Plan_MILP, used for the frontier in R. Excel needed more than 10 minutes at z = 0.5. Check: at z = 0 the cost is identical, and at the GRG buffer HiGHS also gives $3,601.50.
7. `python _build/combine_sweeps.py`, then `Rscript R/02_forecast.R` and `Rscript R/03_simulation.R`. R/03 runs the 1,000-day simulation (seed 809), chooses each policy's cheapest setting per service promise with a 95% margin on those days, and re-tests the choices on 10,000 new days (seed 2027): `output/sim_promises.csv`, `sim_promise_validation.csv` (margin vs point-estimate choice) and `sim_promise_stress.csv`. (Equivalent route without PowerShell: save the solved workbook and run `Rscript R/00_export_from_excel.R`, which reads sheet `Export_for_R` with `readxl`. On the delivered workbook it reproduces `data/model_inputs.csv` and `data/plan_from_excel.csv` to within 1e-14, and R/02–R/03 then give identical outputs.)
8. `python _build/make_extra.py`, `python _build/write_text.py`, `python _build/make_extra.py`: shadow-price table, recommendation text and decision rules.
9. `python _build/build_workbook.py _build/pass2.xlsx`, then `solve_models.ps1 -Mode attach`: writes the final values and saves the Solver models and reports in the workbook.

Cost wording: `PenaltyShort` ($9 per GPU-hour of unserved work, Inputs sheet) is an assumed risk weight used by Buffer_GRG, Backtest_Fri and R/03 (`penalized_cost_mean` = GPU cost + penalty × unserved work). `PriceAPI` is a real purchase price used only by the Sourcing model. The R backlog (`delay`) is a separate service measure, not a second cost.

Solver settings: Integer Optimality 0.1% (about 15–20 s per integer model; at 0, Plan_MILP takes more than 6 minutes). GRG uses central derivatives. Evolutionary uses population 60 and seed 809.
