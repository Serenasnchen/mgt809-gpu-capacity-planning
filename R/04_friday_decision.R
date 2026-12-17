# Guo Yu | MGT809 | Friday replay for the settings chosen in the simulation
# From the project root, in one R session, run
# source("R/03_simulation.R")       # standard project run, refreshes output/*.csv
# source("R/04_friday_decision.R")  # this file, prints results only
# Uses the original policy functions and Friday path. No fitting or retuning.
# Checked with base R 4.1.1 and 4.6.2. The same Friday replay, for all settings, is saved by
# R/05_independent_validation.R (output/validation_friday_all_settings.csv).
local({
  if (!exists("run_z", mode = "function") || !exists("Da") || !exists("prom"))
    stop("Run source('R/03_simulation.R') first in this R session.")
  stopifnot(ncol(Da) == 54, length(cols) == 24, nrow(prom) == 12,
            all(hc$date[idx[cols]] == "2024-05-17"), all(hr[cols] == 0:23))
  groups <- unique(prom$promise)
  stopifnot(length(groups) == 3, all(is.finite(prom$knob)))
  test_day <- function(i) {
    row <- prom[i, ]
    policy <- as.character(row$group)
    k <- row$knob
    run <- switch(policy,
      "Adaptive plan" = run_z(Da, policy, k),
      "Static plan"   = run_z(Da, policy, k),
      "Fixed fleet"   = run_policy(Da, Fv, hr, policy, N = k),
      "Reactive"      = run_policy(Da, Fv, hr, policy, h = k),
      stop("Unknown policy"))
    m <- metrics(Da, run, cols)
    miss <- pmax(0, 1 - run$x[1, cols] / Da[1, cols])
    stopifnot(abs(max(miss) - m$worst) < 1e-9)
    hit <- m$cov >= p$CovTarget - 1e-12
    data.frame(target = c("Mean", "Daily", "Joint")[match(row$promise, groups)],
               policy, setting = row$label, cost_USD = m$gpu_cost,
               coverage_pct = round(100 * m$cov, 2),
               worst_gap_pct = round(100 * m$worst, 2),
               worst_hour_UTC = if (max(miss) > 0) hr[cols][which.max(miss)] else NA,
               daily_ok = hit, both_ok = hit && m$worst <= p$HourCap + 1e-12)
  }
  friday <- do.call(rbind, lapply(seq_len(nrow(prom)), test_day))
  cat("\nMay 17, 2024  /  observed token demand, modeled service and cost\n")
  cat("Target names identify the simulation settings. A single day cannot estimate reliability.\n")
  cat(sprintf("%-7s %-14s %-13s %9s %8s %8s %6s\n",
              "Target", "Policy", "Setting", "GPU USD", "Covered", "Max gap", "UTC"))
  for (i in seq_len(nrow(friday))) {
    with(friday[i, ], cat(sprintf("%-7s %-14s %-13s %9.2f %7.2f%% %7.2f%% %6s\n",
         target, policy, setting, cost_USD, coverage_pct, worst_gap_pct,
         if (is.na(worst_hour_UTC)) "-" else sprintf("%02d:00", worst_hour_UTC))))
  }
  cat("UTC gives the worst hour. A dash means no hourly shortfall.\n")

  cat("\nMean GPU spend per simulated day, by service target (USD)\n")
  for (target in groups) {
    x <- prom[prom$promise == target, ]
    costs <- setNames(x$gpu_cost_mean, x$group)
    a <- costs[["Adaptive plan"]]
    s <- costs[["Static plan"]]
    f <- costs[["Fixed fleet"]]
    r <- costs[["Reactive"]]
    cat(sprintf("%s\n  Adaptive %.3f, Static %.3f, Fixed %.3f, Reactive %.3f\n",
                target, a, s, f, r))
    cat(sprintf("  Adaptive savings vs Fixed $%.3f (%.2f%%), vs Reactive $%.3f, vs Static $%.3f\n",
                f - a, 100 * (1 - a / f), r - a, s - a))
  }
  # Keep 05:00 starting capacity unchanged and skip the 05:00 starts only.
  # Calculate an upper bound on capacity at 07:00 under the one-hour lead.
  if (p$LeadTime == 1 && all(plan$hour == 0:23)) {
    capacity <- min(p$ClusterCap, plan$x[6] + p$MaxStarts)
    need <- plan$demand_plan[8]
    cat(sprintf("\nBase MILP at 07:00 UTC, planned load %.3f, scheduled %.0f GPUs, gap %.2f%%.\n",
                need, plan$x[8], 100 * max(0, 1 - plan$x[8] / need)))
    cat(sprintf("Skipping 05:00 starts leaves at most %.0f GPUs at 07:00 and at least %.2f%% unmet.\n",
                capacity, 100 * max(0, 1 - capacity / need)))
  }
  invisible(friday)
})
