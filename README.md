# Right-Sizing GPU Capacity for LLM Inference under Uncertain Demand

MGT809 final project, Yale SOM. Team: Sining Chen, Ruiyan Ma, Guo Yu (who did what: see [Team](#team)).

**Business decision.** How many GPUs should an LLM service run in each hour of tomorrow, and when should it start new ones? The goal is to keep cost low while still serving almost all requests, both over the whole day and in every single hour.

**Example used in the video.** We plan Friday, May 17, 2024 on Thursday night, using Monday–Thursday data from the Azure LLM Inference Trace 2024 (conversation service, 27.3 million requests). We then test the plan on what actually happened that Friday and on 1,000 simulated days, and re-test the chosen settings on 110,000 new simulated days.

---

## What is in this folder

| File | What it is |
|---|---|
| `MGT809_GPU_Capacity_Model.xlsx` | **The working model.** 16 sheets (+2 Solver sensitivity reports), with a Solver model saved on each optimization sheet. Start at `README`, then `Dashboard`. `Export_for_R` holds the live inputs and plan that R reads. |
| `R/00_export_from_excel.R` | Reads sheet `Export_for_R` from the saved workbook (package `readxl`) and rewrites `data/model_inputs.csv` and `data/plan_from_excel.csv`. Run it after you change Inputs and re-solve in Excel. |
| `R/01_clean_aggregate.R` | Reads the raw trace (27.3M rows) and aggregates it to hourly and 10-minute totals. |
| `R/02_forecast.R` | Regression model comparison (cross-check of the Excel `Forecast` sheet) and forecast-error model. |
| `R/03_simulation.R` | Monte Carlo simulation of 1,000 days × 4 policies, plus frontier and sensitivity runs, and the cheapest setting of each policy for each service promise. |
| `R/04_friday_decision.R` | (Guo Yu) Replays the real Friday for the settings chosen in R/03 and prints the cost differences between policies. Prints only. |
| `R/05_independent_validation.R` | (Ruiyan Ma) Independent validation: freezes every chosen setting and re-tests it on 10,000 + 100,000 new days, under six stress scenarios (model risk), with a re-selection check and a Friday replay. Writes `output/validation_*.csv`. |
| `validation_python/` | (Ruiyan Ma) Python replica of the R simulation with an exact copy of R's random-number generator (reproduces every R output to 1e-15), plus an exact re-solve of the Excel optimization models. Needs Python 3 with `numpy` and `pandas`. |
| `docs/` | `GPU_Decision_Brief.docx` (Guo Yu): a short brief for a manager, with the evidence behind each assumption. `Independent_Validation_Report.docx` (Ruiyan Ma): the validation in full. Each has a PDF copy for reading on GitHub. |
| `data/hourly_conv.csv` | 168 hourly rows: requests, input tokens and output tokens (output of step 1). |
| `data/tenmin_conv.csv`, `data/hourly_code.csv` | 10-minute aggregates (used for the burst check) and the code-assistant trace (not used in the main analysis). |
| `data/model_inputs.csv`, `data/plan_from_excel.csv`, `data/plans_by_buffer.csv` | Exported from the Excel workbook (the first two by `R/00_export_from_excel.R`); read by the R simulation. |
| `output/*.csv` | Results from the R scripts. They are pasted as values (a snapshot) into the `Sim_Results` and `Sensitivity` sheets. |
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
4. `Backtest_Fri` and the "Real Friday" table on `Dashboard` are live formulas and update by themselves. Blue cells in `Inputs` can be changed; re-solve afterwards.
5. **Live vs pasted.** Live formulas: `Forecast`, `Buffer_GRG`, `Plan_MILP`, `LP_Shadow`, `MaxMin`, `Sourcing`, `Reactive_Evo`, `Backtest_Fri`, `Startup_CPM`, `Export_for_R` and the Real-Friday table. **Pasted from R (snapshot of the delivered run):** `Sim_Results`, `Sensitivity` Parts A–B and the simulation tables on `Dashboard`. They do **not** change when you edit Inputs; refresh them with the R steps below.

**R (about 5 minutes; base R, plus the `readxl` package for step 3 only).**
1. Open `MGT809_GPU_Final.Rproj` in RStudio, or `setwd()` to this folder.
2. *(Optional)* Download the raw traces into `data/raw/`, then run `source("R/01_clean_aggregate.R")`. This takes 3–5 minutes. Links:
   - Conversation: <https://github.com/Azure/AzurePublicDataset/releases/download/dataset-llm-2024/AzureLLMInferenceTrace_conv_1week.csv>
   - Code: <https://github.com/Azure/AzurePublicDataset/releases/download/dataset-llm-2024/AzureLLMInferenceTrace_code_1week.csv>

   The aggregated outputs are already included, so you can skip this step.
3. *(Only if you changed the workbook)* save it, then run `source("R/00_export_from_excel.R")` (needs `install.packages("readxl")` once). It refreshes `data/model_inputs.csv` and `data/plan_from_excel.csv` from sheet `Export_for_R` and prints the plan cost as a check. With the delivered workbook this reproduces the shipped CSVs exactly.
4. *(Only if you changed capacity-related inputs: throughput, prices, warm-up, start limit, quota, service targets)* also run `python _build/plans_by_buffer_highs.py` (Python 3 with `numpy` and `scipy`). It re-solves the plan for each buffer level z from the refreshed `data/` files. `R/03_simulation.R` prints a warning if `data/plans_by_buffer.csv` was built with different inputs.
5. Run `source("R/02_forecast.R")` for the forecast-model comparison.
6. Run `source("R/03_simulation.R")` for the 1,000-day simulation (`set.seed(809)`, a few seconds). Results go to `output/*.csv`; paste them into `Sim_Results` / `Sensitivity` if you want the workbook to show the new run.
7. In the same R session, run `source("R/05_independent_validation.R")` (about 3 minutes) for the validation on new days, then `source("R/04_friday_decision.R")` to print the Friday replay.
8. *(Optional, no R or Excel needed)* `cd validation_python`, then `python reproduce.py` (re-creates the R outputs), `python excel_check.py` (exact re-solve of the Excel models), `python validate.py` and `python extra_stress.py` (the validation). Results go to `validation_python/output/`.

## Model in one paragraph

**Serving unit.** One "GPU" = one NVIDIA H200 (141 GB) serving one full copy of a 70B-parameter model in FP8: ~70 GB of weights plus ~60 GB of KV cache (~100 concurrent requests of the trace's ~1,700-token average). So capacity grows one GPU at a time and the integer decisions are per model copy. (In BF16 the same model needs ~140 GB and would not fit on one 80 GB H100.)

Tokens are converted to GPU workload. Workload = input tokens / 3,500 per second + output tokens / 400 per second, divided by 80% target utilization. A **regression** on the daily cycle (Fourier terms, `LINEST`) forecasts tomorrow by hour, and its residuals give a forecast-error model. A **GRG Nonlinear** model chooses a safety buffer for each hour, newsvendor-style. The core **integer program** chooses, for each hour, how many GPUs to run (`x`) and how many to start (`y`). Each GPU start costs 30 minutes of paid warm-up and serves only from the next hour. At most 6 GPUs can start per hour and the quota is 72. The plan must serve ≥ 99% of the day's workload and leave ≤ 5% unserved in any single hour. The day wraps around midnight. Extensions:

- shadow prices from the LP relaxation
- max-min worst-hour protection under a budget cut
- a binary reserved-contract / on-demand / API make-vs-buy mix
- the best reactive autoscaler tuned with the **Evolutionary** solver
- a critical-path crashing LP for GPU start-up

Policies are tested on the real Friday and in an **R Monte Carlo** simulation of 1,000 days, with day-level and hour-level forecast errors. Work not served within its hour is (a) priced at an **assumed shortfall penalty** of $9 per GPU-hour (a risk weight equal to 3× the GPU price, not a payment) and (b) tracked as a backlog that waits for spare GPUs, reported separately as a service measure ("backlog clearing time", a proxy for delay). The penalty is not paid twice: costs are GPU cost + penalty; the backlog is only a service measure.

## Results

All numbers are per day for one cluster with a 72-GPU quota, at an assumed $3 per H200 GPU-hour on demand (every $ figure scales with this price). They come from the workbook (`Dashboard`) and the R outputs in `output/`.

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
  | Max-min | 96.05% | 94.6% | 0 |
  | Minimize total shortfall | 96.54% | at most 89.7% | at least 4 (6 in the plan shown: the 01–02, 07–08 and 13–14 ramp hours) |

  Max-min gives up about half a point of daily coverage to lift the worst hour by at least 5 points. "Minimize total shortfall" has many tied optimal plans, so its row gives bounds that hold for every one of them (`_build/maxmin_highs.py`). All GPU counts, including starts, are whole numbers: active GPUs are declared integer, and a tiny tie-break (fewest starts) makes the starts whole too; the sheet checks this in cell C12, and HiGHS with both declared integer finds the same worst hour.

**5. Current practice vs our recommendation (Backtest_Fri, Sim_Results).**

| Per day | Fixed fleet (66) | Reactive autoscaler (tuned by Evolutionary) | Static plan | **Adaptive plan** |
|---|---|---|---|---|
| Real Friday: GPU cost | $4,752 | $3,716 | $3,602 | **$3,393** |
| Real Friday: coverage / worst hour short | 100% / 0% | 96.6% / 29% | 99.5% / 4% | **98.7% / 10%** |
| 1,000 days: mean GPU cost | $4,752 | $4,040 | $3,602 | **$3,647** |
| 1,000 days: mean coverage | 99.99% | 97.8% | 98.7% | **99.2%** |
| 1,000 days: share of days ≥ 99% | 100% | 13% | 57% | **72%** |
| 1,000 days: worst-hour shortfall, 90th pct | 0% | 27% | 12% | **12%** |
| 1,000 days: days meeting both rules (99% and no hour > 5% short) | 99.5% | 1% | 41% | **31%** |
| 1,000 days: backlog clearing time, 90th pct (min, proxy) | 0 | 40 | 78 | **15** |

The adaptive plan is the Solver plan, rescaled every hour by actual/forecast demand over the last 6 hours.
- **Versus the fixed fleet:** it saves $1,105 per day (23%). That is about $403k per year *if every day looked like this test week* (same demand pattern and prices); treat it as an order of magnitude, not a forecast.
- **Versus the reactive autoscaler:** it saves $393 per day and serves more. To reach the same 99.2% coverage, the reactive rule needs 15% headroom and costs $4,392 per day, which is $746 more.
- The real Friday ran 11% below forecast. The static plan therefore over-served (99.5%), while the adaptive plan shut GPUs down and saved a further $209.
- Excel's `Backtest_Fri` and the R replay give identical numbers.

**6. Compare at the same service promise (Sim_Results, Dashboard).** "99% on average" is not "99% every day": with the base buffer only 72% of simulated days reach 99%, and only 31% meet both rules (99% of the day AND no hour more than 5% short) on the same day. So each policy is tuned to its cheapest setting that keeps a given promise on the 1,000 days (fleet size N = 40–72, reactive headroom 0–60%, buffer z = 0–2.5 in steps of 0.125):

| Service promise (1,000 simulated days) | Adaptive plan | Static plan | Fixed fleet | Reactive | Best vs fixed fleet, same promise |
|---|---|---|---|---|---|
| 99% of the work on average | **$3,626** (z = 0.5) | $3,656 (z = 0.875) | $4,104 (N = 57) | $4,327 (13%) | −12% |
| 99% on at least 9 days in 10 (**our default**) | **$3,725** (z = 1) | $3,791 (z = 1.5) | $4,320 (N = 60) | $4,608 (23%) | −14% |
| 99% AND no hour > 5% short, on the same day, 9 days in 10 | **$3,895** (z = 1.75) | **$3,899** (z = 2) | $4,536 (N = 63) | $4,837 (37%) | −14% |
| Current practice A: fleet sized for the peak | | | $4,752 (N = 66) | | |

(The base plan, with the GRG buffer from the Excel model, also keeps the first promise, at $3,647.)

- **Planning beats a right-sized fixed fleet by 12–14% at the same promise.** The 23% headline compares with the peak-sized fleet that is current practice; this is the fairer, service-matched number.
- **The tuned reactive autoscaler costs 5–7% more than a right-sized fixed fleet at the same promise.** It reacts an hour late, so it must carry large headroom.
- **Default (99% on 9 days in 10): adaptive z = 1**, $595 per day (13.8%) below 60 fixed GPUs. Its edge over static z = 1.5 is only $66 per day, so the hourly adjustment must cost less than that to run; otherwise use the static plan.
- **Strictest promise: adaptive z = 1.75 and static z = 2 tie** ($3.80 apart). Choose static if the daily level is stable and adaptive if whole days can shift (see the stress tests below). For a safety margin, adaptive z = 2 costs $49 more per day ($3,943), still 13% below a 63-GPU fleet.

**6b. Independent validation (Ruiyan Ma; `R/05_independent_validation.R`, `validation_python/`, `docs/Independent_Validation_Report.docx`).** A setting picked on 1,000 days can look better than it is: adaptive z = 1.75 met the strictest promise on 90.1% of those days, with a 95% interval of 88.1–91.8%. So every chosen setting was **frozen** and re-run on new demand days; nothing was re-tuned.

| Promise measure (share of days, 95% Wilson interval) | Chosen on 1,000 days | 10,000 new days (seed 2026) | 100,000 more days (seeds 2027–2036) |
|---|---|---|---|
| Strictest: adaptive z = 1.75 | 90.1% [88.1–91.8] | 92.1% [91.6–92.6] | 92.5% |
| Strictest: static z = 2 | 92.9% [91.1–94.3] | 94.7% [94.2–95.1] | 94.6% |
| Strictest: fixed fleet, 63 GPUs | 93.4% [91.7–94.8] | 94.2% [93.7–94.7] | 94.0% |
| Strictest: reactive, 37% headroom | 90.2% [88.2–91.9] | 91.8% [91.3–92.4] | 91.9% |
| Strictest: adaptive z = 2 (safety option) | 93.5% [91.8–94.9] | 95.0% [94.5–95.4] | 95.2% |
| Default: adaptive z = 1 | 93.6% [91.9–95.0] | 95.1% [94.7–95.5] | 94.8% |
| Default: static z = 1.5 | 91.9% [90.0–93.4] | 93.2% [92.7–93.7] | 93.2% |
| Default: reactive, 23% headroom | 90.4% [88.4–92.1] | 90.6% [90.1–91.2] | 91.0% |

- **All 12 chosen settings keep their promise** on the new days, with the whole 95% interval above the target (the average-coverage settings too). Costs move by less than $4 per day. The 1,000 days were a slightly harsh sample.
- **Reproduction:** an independent Python re-implementation (with an exact copy of R's random-number generator) reproduces every number in the R outputs to 1e-15, and an exact dynamic program confirms that the core plan and all 21 buffer-level plans are global optima. Of the 29 Excel Solver sweep points, 20 are exact and 8 are at most $1.50 above the optimum (Solver's 0.1% integer tolerance).
- **More days change the ranking near 90%, not the conclusion.** Re-selecting on the 10,000 new days and confirming on the other 100,000 finds static z = 1.875 ($3,872) enough for the strictest promise and adaptive z = 0.875 ($3,702) for the default. That is why we call the strictest promise a tie. The 12–15% saving against a matching fixed fleet holds.
- **Model risk (stress tests on the same 10,000 new days):** the pass rates are conditional on our error model, which comes from four weekdays.

  | Strictest promise: share of days meeting both rules | Same error model | Whole day 11% below | Hour errors autocorrelated | Hour errors heavy-tailed | Day-level errors ×1.5 | Whole day 5% above |
  |---|---|---|---|---|---|---|
  | Adaptive z = 1.75 | 92.1% | 97.7% | 92.6% | 86.5% | 86.2% | 80.4% |
  | Static z = 2 | 94.7% | 100% | 95.3% | 88.5% | 88.2% | 70.0% |
  | Adaptive z = 2 (safety option) | 95.0% | 99.4% | 95.3% | 90.3% | 89.2% | 84.3% |

  The day-level error s.d. (4.2%) comes from only four day means (95% interval about 2.4–15.7%), and the real Friday was a −2.6 s.d. day under it. If day-level errors are 1.5× larger or a whole day runs 5% high, no setting keeps the promise; a buffer of z ≈ 2.1 restores it (adaptive $3,976 or static $3,927 per day with 1.5× errors; under a +5% day only the adaptive plan gets there, at z = 2.125). The saving against a matching fixed fleet stays 13–15%. Only the adaptive plan can absorb a whole-day shift, because it rescales with the last six hours of demand; on a day 11% below forecast it also spends $357 less than the static plan.

**6c. The real Friday for the chosen settings (Guo Yu; `R/04_friday_decision.R`).** The default setting, adaptive z = 1, served 99.45% of Friday's work for $3,459, but the first hour (00:00 UTC) was 7.0% short: a daily promise alone can hide a bad hour, which is exactly the professor's point. Adaptive z = 1.75 ($3,625.50, worst hour 2.6% short) and static z = 2 ($3,898.50, no shortfall) met both rules. (`Backtest_Fri` uses the base GRG buffer, so it shows $3,393 for the adaptive plan.) Why planning ahead matters at all: the plan runs 45 GPUs at 05:00 and 57 at 07:00 UTC. With at most six starts per hour, waiting until 06:00 to react leaves at most 51 GPUs at 07:00 and at least 13% of that hour's work unserved.

**7. When the advice changes (Sensitivity, Startup_CPM, Sourcing).**
- **Faster start-up is not worth buying once you plan ahead.** Cutting start-up to 15 minutes costs $258 per day (critical-path crashing LP), but zero lead time is worth only $4 per day to the adaptive plan. It is worth $112 per day to the reactive rule.
- **Forecast level shifts:** never run the static plan alone. If the day runs 10% above forecast, its coverage falls to 93.1%; the adaptive plan keeps 98.2%.
- **Error model wrong (day-level errors 1.5× larger, or a whole day 5% high):** raise the buffer to z ≈ 2.1 and re-estimate the error model weekly; add a day-of-week effect once there are several weeks of data (section 6b).
- **Hourly adjustment has an operating cost:** above about $66 per day, the static plan with z = 1.5 is cheaper overall for the default promise.
- **Hardware efficiency:** GPU throughput is the biggest cost lever, about ±$330–400 per day for ±10%. At −20% throughput, no plan fits within the 72-GPU quota.
- **Reserved contract (make-vs-buy, binary variable):** if 24-hour reserved GPUs cost $2.00 (vs $3.00 on demand), reserve 48 GPUs for the base load and plan only the layer above it.
  - That costs $2,583 per day: 28% below the all-on-demand plan, and 18% below a fixed 66-GPU fleet on the same contract.
  - The advantage shrinks as the reserved price rises and disappears near price parity.
  - Sending overflow to a 3×-priced API is almost never worth it.

## Data and honesty notes

- **Data:** Microsoft Azure, *Azure LLM Inference Trace 2024* (CC-BY 4.0). Citation: Stojkovic, Zhang, Goiri, Torrellas, Choukse, "DynamoLLM: Designing LLM Inference Clusters for Performance and Energy Efficiency," HPCA 2025.
- **What the trace lacks:** GPU counts, latency and prices. Throughput, prices, warm-up time, start limits and the cluster quota are planning assumptions. Each is listed in the `Inputs` sheet with its rationale and varied in `Sensitivity`.
- **What the results describe:** a modeled cluster, not Azure's real operations. "Shortfall" is workload not served within its hour; it waits in a backlog. Its $9/GPU-hour price is an assumed penalty (risk weight), not a payment.
- **Validation is limited:** one held-out day (Friday) plus simulated days whose error model is estimated from only 4 weekdays. The 110,000 new days remove the simulation noise and the selection bias of grading a setting on the days it was chosen on; they do not fix the error model itself, because they are drawn from the same 4-weekday estimates (the stress tests in 6b show what happens when it is wrong). Treat the simulation as scenario analysis of short-term variability, not a measured long-run SLA; holidays, seasonality and week-to-week change are not covered.
- **Solver tolerance:** the Excel integer models stop within 0.1% of the optimum. An exact re-solve found the delivered plans optimal and the sweep points at most $1.50 above the optimum.
- **Tied optimal plans:** some models have many equally good solutions (for example "minimize total shortfall" on the MaxMin sheet). Where the choice of tied plan could change a reported number, we report bounds that hold for every optimal plan.
- **Start-up lead time** is fixed by the model structure (a GPU started in hour t serves from t+1). The `LeadTime` cell on `Inputs` is shown for reference only; the R simulation varies it separately (0, 1, 2 hours).
- **Day count:** the conversation trace covers exactly 7 days (Sun May 12 – Sat May 18, 2024, UTC). Our proposal mentioned ~10 days, so we train on Mon–Thu and test on Friday.
- **Raw data:** the raw CSVs (1.8 GB) are not included in the zip. `R/01_clean_aggregate.R` rebuilds the hourly file from them.

## External checks on the assumptions (Guo Yu, December 16, 2026)

The [Azure trace](https://github.com/Azure/AzurePublicDataset/blob/master/AzureLLMInferenceDataset2024.md) provides request times and token counts; GPU workload comes from assumed processing rates. [NVIDIA's H200 specifications](https://www.nvidia.com/en-us/data-center/h200/) (141 GB, 4.8 TB/s) support the memory and bandwidth checks; the exact token rates require benchmarking. [Koyeb](https://www.koyeb.com/pricing) listed one H200 at $3/hour on December 16, 2026 (Runpod Secure Cloud: $5.29/hour), so $3 is one price scenario: multiply the 198 GPU-hours per day saved against 60 fixed GPUs by your own rate. [AWS](https://docs.aws.amazon.com/sagemaker/latest/dg/endpoint-auto-scaling-policy.html) documents both reactive and scheduled scaling, and its [cold-start example](https://aws.amazon.com/blogs/machine-learning/reduce-inference-cold-starts-on-amazon-sagemaker-hyperpod-with-model-caching/) shows why start-up lead time matters. The one-hour planning delay, half-hour billed warm-up, cluster limits and service thresholds remain scenario assumptions. Details: `docs/GPU_Decision_Brief.docx`.

## Team

- **Sining Chen:** problem framing, the Excel optimization models (forecast, GRG buffer, integer plan, LP shadow prices, max-min, sourcing, Evolutionary reactive rule, critical path), the R simulation (`R/00`–`R/03`) and the workbook.
- **Ruiyan Ma:** independent validation: `R/05_independent_validation.R`, the Python replica and exact re-solve in `validation_python/`, and `docs/Independent_Validation_Report.docx`.
- **Guo Yu:** the manager's decision brief with external checks on the assumptions (`docs/GPU_Decision_Brief.docx`) and the Friday replay of the chosen settings (`R/04_friday_decision.R`).
