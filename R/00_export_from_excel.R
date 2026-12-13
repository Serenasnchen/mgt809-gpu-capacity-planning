# =============================================================================
# MGT809 Final Project - GPU Capacity Planning for LLM Inference
# Step 0 (only needed after you change the workbook): refresh R's inputs from Excel
#
# Use it like this:
#   1. In Excel, change blue cells on the Inputs sheet, then re-solve Buffer_GRG and
#      Plan_MILP (Data > Solver > Solve) and SAVE the workbook.
#   2. In R: source("R/00_export_from_excel.R")   # writes the two CSV files below
#            source("R/02_forecast.R")            # forecast-error model
#            source("R/03_simulation.R")          # 1,000-day simulation -> output/*.csv
#
# Reads sheet "Export_for_R" of MGT809_GPU_Capacity_Model.xlsx (live formulas that
# point at Inputs, Buffer_GRG, Forecast and Plan_MILP) and writes
#   data/model_inputs.csv    (name, value of every named input)
#   data/plan_from_excel.csv (hour, forecast, sd_total, sd_hour, buffer, demand_plan, x, y)
#
# Needs the readxl package once: install.packages("readxl")
# Note: the Sim_Results and Sensitivity (Part B) sheets are a snapshot of the delivered
# run; they do not change by themselves. The new results are in output/*.csv.
# The buffer frontier (data/plans_by_buffer.csv) is re-made by _build/plans_by_buffer_highs.py.
# =============================================================================

if (!requireNamespace("readxl", quietly = TRUE))
  stop("This step needs the readxl package. Run install.packages(\"readxl\") once, then source this file again.")

wbk <- "MGT809_GPU_Capacity_Model.xlsx"
if (!file.exists(wbk)) stop("Run this from the project folder (where ", wbk, " is).")

inp <- as.data.frame(readxl::read_excel(wbk, sheet = "Export_for_R", range = "A4:B60", col_names = TRUE))
inp <- inp[!is.na(inp$name), c("name", "value")]

plan <- as.data.frame(readxl::read_excel(wbk, sheet = "Export_for_R", range = "D4:K28", col_names = TRUE))
if (nrow(plan) != 24 || any(is.na(plan$x)))
  stop("Plan_MILP has no solution saved. Solve Plan_MILP in Excel and save the workbook first.")

write.csv(inp, "data/model_inputs.csv", row.names = FALSE)
write.csv(plan, "data/plan_from_excel.csv", row.names = FALSE)
cat("Wrote data/model_inputs.csv (", nrow(inp), " inputs) and data/plan_from_excel.csv (24 hours).\n", sep = "")
cat("Plan cost check: ", sum(inp$value[inp$name == "PriceGPU"] * (plan$x + inp$value[inp$name == "WarmUp"] * plan$y)),
    " $/day (should equal Plan_MILP!M36).\n", sep = "")
