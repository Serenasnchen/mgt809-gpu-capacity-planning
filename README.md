# Right-Sizing GPU Capacity for LLM Inference under Uncertain Demand

MGT809 final project. Sining Chen, Yale SOM.

**Business decision.** How many GPUs should an LLM service run in each hour of tomorrow, and when should it start new ones? The goal is to keep cost low while still serving almost all requests, both over the whole day and in every single hour.

**Example used in the video.** We plan Friday, May 17, 2024 on Thursday night, using Monday–Thursday data from the Azure LLM Inference Trace 2024 (conversation service, 27.3 million requests). We then test the plan on what actually happened that Friday, and on 1,000 simulated days.

---

## What is in this folder

| File | What it is |
|---|---|
| `MGT809_GPU_Capacity_Model.xlsx` | **The working model.** 15 sheets (+2 Solver sensitivity reports), with a Solver model saved on each optimization sheet. Start at `README`, then `Dashboard`. |
| `R/01_clean_aggregate.R` | Reads the raw trace (27.3M rows) and aggregates it to hourly and 10-minute totals. |
| `R/02_forecast.R` | Regression model comparison (cross-check of the Excel `Forecast` sheet) and forecast-error model. |
| `R/03_simulation.R` | Monte Carlo simulation of 1,000 days × 4 policies, plus frontier and sensitivity runs. |
| `data/hourly_conv.csv` | 168 hourly rows: requests, input tokens and output tokens (output of step 1). |
| `data/tenmin_conv.csv`, `data/hourly_code.csv` | 10-minute aggregates (used for the burst check) and the code-assistant trace (not used in the main analysis). |
| `data/model_inputs.csv`, `data/plan_from_excel.csv`, `data/plans_by_buffer.csv` | Exported from the Excel workbook; read by the R simulation. |
| `output/*.csv` | Results from the R scripts. They are also pasted into the `Sim_Results` and `Sensitivity` sheets. |
| `MGT809_GPU_Final.Rproj` | Open this in RStudio so the working directory is set correctly. |
| `_build/` | How the workbook was built and solved automatically (not needed to use it): `build_workbook.py` writes the sheets, `solve_models.ps1` / `sweeps.ps1` drive Excel Solver, and `maxmin_highs.py` / `plans_by_buffer_highs.py` are exact-solver (HiGHS) cross-checks. See `_build/BUILD.md`. |

## How to reproduce the example in the video

**Excel (about 5 minutes).**
1. Open `MGT809_GPU_Capacity_Model.xlsx`. Enable the Solver add-in if needed: File → Options → Add-ins → Manage *Excel Add-ins* → Go → tick **Solver Add-in**.
2. Every optimization sheet already stores its Solver model. Go to the sheet, open **Data → Solver**, and click **Solve**. Run them in this order:
   - `Buffer_GRG`: GRG Nonlinear, about 20–40 seconds. The sheet shows that three different starting points reach the same optimum (the problem is convex).
   - `Plan_MILP`: Simplex LP with integer constraints, the core model (about 15–20 seconds).
   - `LP_Shadow`: Simplex LP, about 1 minute. Choose **Sensitivity** in the Solver Results dialog (a translated copy is saved as `LP_Sensitivity_Report`).
   - `MaxMin`, `Sourcing`, `Startup_CPM`: Simplex LP (integer / binary where noted), 10–20 seconds each.
   - `Reactive_Evo`: Evolutionary, about 2 minutes (random seed 809 is saved). Results can vary slightly between runs.
3. Integer models use Solver **Options → Integer Optimality (%) = 0.1** (already saved with each model). At 0.1% the core plan reaches the same cost as an exact solver (HiGHS) on our test case; at 0 Solver needs more than 6 minutes.
   The `MaxMin` comparison column ("minimize total shortfall" with the same budget) is pasted as values: with that objective many hours are interchangeable and Excel's branch-and-bound runs for a very long time, so it was solved exactly with `_build/maxmin_highs.py` (Python + HiGHS). The same script re-solves the max-min model as a check (same worst-hour coverage as Excel).
4. `Backtest_Fri` and `Dashboard` update by themselves. Blue cells in `Inputs` can be changed; re-solve afterwards.

**R (about 5 minutes; base R only, no packages needed).**
1. Open `MGT809_GPU_Final.Rproj` in RStudio, or `setwd()` to this folder.
2. *(Optional)* Download the raw traces into `data/raw/`, then run `source("R/01_clean_aggregate.R")`. This takes 3–5 minutes. Links:
   - Conversation: <https://github.com/Azure/AzurePublicDataset/releases/download/dataset-llm-2024/AzureLLMInferenceTrace_conv_1week.csv>
   - Code: <https://github.com/Azure/AzurePublicDataset/releases/download/dataset-llm-2024/AzureLLMInferenceTrace_code_1week.csv>

   The aggregated outputs are already included, so you can skip this step.
3. Run `source("R/02_forecast.R")` for the forecast-model comparison.
4. Run `source("R/03_simulation.R")` for the 1,000-day simulation (`set.seed(809)`, under 1 minute).

## Model in one paragraph

Tokens are converted to GPU workload. Workload = input tokens / 3,500 per second + output tokens / 400 per second, divided by 80% target utilization. A **regression** on the daily cycle (Fourier terms, `LINEST`) forecasts tomorrow by hour, and its residuals give a forecast-error model. A **GRG Nonlinear** model chooses a safety buffer for each hour, newsvendor-style. The core **integer program** chooses, for each hour, how many GPUs to run (`x`) and how many to start (`y`). Each GPU start costs 30 minutes of paid warm-up and serves only from the next hour. At most 6 GPUs can start per hour and the quota is 72. The plan must serve ≥ 99% of the day's workload and leave ≤ 5% unserved in any single hour. The day wraps around midnight. Extensions:

- shadow prices from the LP relaxation
- max-min worst-hour protection under a budget cut
- a binary reserved-contract / on-demand / API make-vs-buy mix
- the best reactive autoscaler tuned with the **Evolutionary** solver
- a critical-path crashing LP for GPU start-up

Policies are tested on the real Friday and in an **R Monte Carlo** simulation of 1,000 days, with day-level and hour-level forecast errors and a backlog (queue) recursion.

## Results

All numbers are per day for one cluster with a 72-GPU quota, at $3 per GPU-hour on demand. They come from the workbook (`Dashboard`) and the R outputs in `output/`.

**1. Forecast (Forecast sheet, R/02).** A Fourier regression with K = 4 (9 parameters, `LINEST`) explains 88% of the hourly variation on Mon–Thu. Its leave-one-day-out error is 5.9%, versus 6.6% for "same hour yesterday". The 24 hour-of-day dummies do about as well (5.8%) with 24 parameters. Friday came in 11% below every model: no model trained on Mon–Thu can see the "Friday effect".

**2. Core plan (Buffer_GRG → Plan_MILP).**
- The GRG newsvendor model sets a safety buffer of 3.9% on average. Three starting points reach the same optimum (objective $3,674.54).
- The integer program then costs **$3,601.50 per day**:
  - 1,200.5 GPU-hours and 41 GPU starts.
  - Peak of 62 active GPUs.
  - 99.0% of the planned workload served.
  - No hour more than 4.2% short.
- That is 24% less than a fixed fleet sized for the historical peak (66 GPUs, $4,752).
- The plan starts GPUs in the hours *before* each ramp (22:00–23:00, 04:00–06:00, 11:00–12:00).
- An exact MILP solver (HiGHS) finds the same cost.

**3. Shadow prices (LP_Shadow).**
- Each extra GPU-hour of allowed shortfall saves $3.75, so raising daily coverage by 0.1 point costs about $4.50 per day.
- One extra GPU already warm at 00:00 or 06:00 would save $2.25.
- Integrality (whole GPUs) costs only $5.83 per day.

**4. The worst hour, as the professor asked (MaxMin, Sensitivity A).**
- With the hourly cap tightened from 5% to 1%, the plan costs only $48 per day more.
- Under a 3% budget cut, the two objectives spend the money differently:

  | Same budget | Daily coverage | Worst-hour coverage | Hours below 93% |
  |---|---|---|---|
  | Max-min | 95.9% | 94.6% | 0 |
  | Minimize total shortfall | 96.5% | 87.6% | 6 (the 01–02, 07–08 and 13–14 ramp hours) |

**5. Current practice vs our recommendation (Backtest_Fri, Sim_Results).**

| Per day | Fixed fleet (66) | Reactive autoscaler (tuned by Evolutionary) | Static plan | **Adaptive plan** |
|---|---|---|---|---|
| Real Friday: GPU cost | $4,752 | $3,716 | $3,602 | **$3,393** |
| Real Friday: coverage / worst hour short | 100% / 0% | 96.6% / 29% | 99.5% / 4% | **98.7% / 10%** |
| 1,000 days: mean GPU cost | $4,752 | $4,040 | $3,602 | **$3,647** |
| 1,000 days: mean coverage | 99.99% | 97.8% | 98.7% | **99.2%** |
| 1,000 days: share of days ≥ 99% | 100% | 13% | 57% | **72%** |
| 1,000 days: worst-hour shortfall, 90th pct | 0% | 27% | 12% | **12%** |
| 1,000 days: backlog delay, 90th pct (min) | 0 | 40 | 78 | **15** |

The adaptive plan is the Solver plan, rescaled every hour by actual/forecast demand over the last 6 hours.
- **Versus the fixed fleet:** it saves $1,105 per day (23%), about $403k per year.
- **Versus the reactive autoscaler:** it saves $393 per day and serves more. To reach the same 99.2% coverage, the reactive rule needs 15% headroom and costs $4,392 per day, which is $746 more.
- The real Friday ran 11% below forecast. The static plan therefore over-served (99.5%), while the adaptive plan shut GPUs down and saved a further $209.
- Excel's `Backtest_Fri` and the R replay give identical numbers.

**6. When the advice changes (Sensitivity, Startup_CPM, Sourcing).**
- **Safety buffer:** raise it to z = 1 (about 6%) if management wants 99% on 9 days out of 10. That costs $3,725 per day, and 94% of days reach 99%.
- **Faster start-up is not worth buying once you plan ahead.** Cutting start-up to 15 minutes costs $258 per day (critical-path crashing LP), but zero lead time is worth only $4 per day to the adaptive plan. It is worth $112 per day to the reactive rule.
- **Forecast level shifts:** never run the static plan alone. If the day runs 10% above forecast, its coverage falls to 93.1%; the adaptive plan keeps 98.2%.
- **Hardware efficiency:** GPU throughput is the biggest cost lever, about ±$330–400 per day for ±10%. At −20% throughput, no plan fits within the 72-GPU quota.
- **Reserved contract (make-vs-buy, binary variable):** if 24-hour reserved GPUs cost $2.00 (vs $3.00 on demand), reserve 48 GPUs for the base load and plan only the layer above it.
  - That costs $2,583 per day: 28% below the all-on-demand plan, and 18% below a fixed 66-GPU fleet on the same contract.
  - The advantage shrinks as the reserved price rises and disappears near price parity.
  - Sending overflow to a 3×-priced API is almost never worth it.

## Data and honesty notes

- **Data:** Microsoft Azure, *Azure LLM Inference Trace 2024* (CC-BY 4.0). Citation: Stojkovic, Zhang, Goiri, Torrellas, Choukse, "DynamoLLM: Designing LLM Inference Clusters for Performance and Energy Efficiency," HPCA 2025.
- **What the trace lacks:** GPU counts, latency and prices. Throughput, prices, warm-up time, start limits and the cluster quota are planning assumptions. Each is listed in the `Inputs` sheet with its rationale and varied in `Sensitivity`.
- **What the results describe:** a modeled cluster, not Azure's real operations. "Shortfall" is workload not served within its hour; it would queue, slow down, or go to an external API.
- **Day count:** the conversation trace covers exactly 7 days (Sun May 12 – Sat May 18, 2024, UTC). Our proposal mentioned ~10 days, so we train on Mon–Thu and test on Friday.
- **Raw data:** the raw CSVs (1.8 GB) are not included in the zip. `R/01_clean_aggregate.R` rebuilds the hourly file from them.
