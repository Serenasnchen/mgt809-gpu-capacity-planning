# =============================================================================
# MGT809 Final Project - GPU Capacity Planning for LLM Inference
# Step 3: Monte Carlo simulation of four capacity policies (1,000 demand days)
#
# Policies (same rules as the Excel sheet "Backtest_Fri"):
#   Fixed fleet   - keep FixedN GPUs all day (current practice A)
#   Reactive      - autoscaler tuned in Excel "Reactive_Evo" (current practice B)
#   Static plan   - run exactly the Solver plan from Excel "Plan_MILP"
#   Adaptive plan - Solver plan rescaled every hour by (actual / forecast) of the
#                   last 6 hours; starts still need 1 hour (our recommendation)
#
# Inputs : data/model_inputs.csv, data/plan_from_excel.csv (exported from the Excel
#          workbook; refresh them with R/00_export_from_excel.R after changing Inputs),
#          data/plans_by_buffer.csv (frontier plans, _build/plans_by_buffer_highs.py),
#          data/hourly_conv.csv
#
# How shortfall is counted (two separate measures, no double counting):
#   * Penalized cost = GPU cost + PenaltyShort x (work not served within its hour).
#     PenaltyShort ($9 per GPU-hour of work, = 3x the GPU price) is an ASSUMED risk
#     weight for making users wait, not a payment to anyone.
#   * Backlog: the same unserved work waits for the next hour with spare GPUs
#     (MoWay recursion). "delay" = backlog / active GPUs x 60, i.e. minutes needed to
#     clear the queue at full speed - a proxy, not a measured user response time.
# Outputs: output/sim_summary.csv, output/sim_frontier.csv, output/sim_sensitivity.csv,
#          output/sim_cost_hist.csv, output/backtest_check.csv, output/value_of_fast_start.csv
#
# Base R only. Run from the project folder. Runtime < 1 minute.
# =============================================================================

set.seed(809)
S <- 1000                                   # number of simulated days

inp <- read.csv("data/model_inputs.csv", stringsAsFactors = FALSE)
p <- as.list(setNames(as.numeric(inp$value), inp$name))
pen <- if (!is.null(p$PenaltyShort) && !is.na(p$PenaltyShort)) p$PenaltyShort else p$PriceAPI  # shortfall penalty
plan <- read.csv("data/plan_from_excel.csv")
pbb  <- read.csv("data/plans_by_buffer.csv")
F24  <- plan$forecast                       # weekday forecast (GPUs) by hour 0-23
sdh  <- plan$sd_hour                        # hour-level error s.d. (share of forecast)
sdd  <- p$SdDay                             # day-level error s.d.

# ---------------------------------------------------------------------------
# One policy on a matrix of demand paths (rows = scenarios, columns = hours).
# Column `init` is the last hour before the policy takes over (its state is set
# there, as in row 25 of Backtest_Fri). Lead time = hours between starting a GPU
# and the GPU serving (1 in the Excel models).
# ---------------------------------------------------------------------------
run_policy <- function(Dm, Fv, hr, pol, planX = plan$x, planY = plan$y, lead = 1,
                       h = p$ReactH, g = p$ReactG, d = p$ReactD, N = p$FixedN, init = 6) {
  nS <- nrow(Dm); nT <- ncol(Dm)
  Cap <- p$ClusterCap; MaxS <- p$MaxStarts
  x <- matrix(0, nS, nT); y <- matrix(0, nS, nT)
  tgt <- matrix(NA, nS, nT + 3)              # target capacity for each hour
  for (t in init:nT) {
    hn <- (hr[t] + lead) %% 24               # hour whose capacity we decide now
    D1 <- Dm[, t - 1]; D2 <- Dm[, t - 2]
    if (pol == "Reactive") {
      sig <- D1 + (lead + 1) * g * (D1 - D2)  # last hour + trend
      tn <- pmin(Cap, pmax(0, ceiling((1 + h) * sig)))
      dd <- d
    } else if (pol == "Adaptive plan") {
      w <- max(1, t - p$AdaptWin):(t - 1)
      ratio <- pmin(p$AdaptHi, pmax(p$AdaptLo, rowSums(Dm[, w, drop = FALSE]) / sum(Fv[w])))
      tn <- pmin(Cap, ceiling(planX[hn + 1] * ratio))
      dd <- p$AdaptD
    }
    if (pol == "Fixed fleet") { x[, t] <- N; next }
    if (pol == "Static plan") { x[, t] <- planX[hr[t] + 1]; y[, t] <- planY[hr[t] + 1]; next }
    if (t == init) {                         # starting state
      x[, t] <- if (pol == "Reactive") pmin(Cap, ceiling((1 + h) * D1)) else planX[hr[t] + 1]
    } else if (lead == 0) {                  # GPUs come up within the same hour
      up <- pmin(tn, x[, t - 1] + MaxS, Cap)
      down <- ifelse(x[, t - 1] > (1 + dd) * tn, tn, x[, t - 1])
      x[, t] <- ifelse(tn >= x[, t - 1], up, down)
      y[, t] <- pmax(0, x[, t] - x[, t - 1])
      next
    } else {
      avail <- x[, t - 1] + y[, t - lead]
      x[, t] <- pmin(Cap, ifelse(avail > (1 + dd) * tgt[, t], tgt[, t], avail))
    }
    if (t == init && lead >= 1) tgt[, t + 1:lead] <- tn   # assume targets already set
    tgt[, t + lead] <- tn
    inflight <- if (lead == 2) y[, t - 1] else 0
    y[, t] <- pmax(0, pmin(MaxS, tn - x[, t] - inflight, Cap - x[, t] - inflight))
  }
  list(x = x, y = y)
}

metrics <- function(Dm, r, cols, init = 6) {
  short <- pmax(Dm - r$x, 0)          # keep matrix shape
  Dd <- Dm[, cols, drop = FALSE]; sh <- short[, cols, drop = FALSE]
  gpu_cost <- p$PriceGPU * (rowSums(r$x[, cols, drop = FALSE]) + p$WarmUp * rowSums(r$y[, cols, drop = FALSE]))
  unserved <- rowSums(sh)
  cov <- 1 - unserved / rowSums(Dd)
  worst <- apply(sh / Dd, 1, max)
  h5 <- rowSums(sh / Dd > 0.05)
  # backlog (MoWay recursion): unserved work waits for the next hour with spare GPUs.
  # delay = minutes to clear the backlog at the current fleet size (proxy for waiting)
  b <- rep(0, nrow(Dm)); delay <- rep(0, nrow(Dm))
  for (j in (init + 1):ncol(Dm)) {
    b <- pmax(0, b + Dm[, j] - r$x[, j])
    if (j %in% cols) delay <- pmax(delay, ifelse(r$x[, j] > 0, b / r$x[, j] * 60, 0))
  }
  data.frame(gpu_cost, penalized = gpu_cost + pen * unserved, cov, worst, h5, delay)
}

summ <- function(m) c(gpu_cost_mean = mean(m$gpu_cost), gpu_cost_p90 = unname(quantile(m$gpu_cost, 0.9)),
                      penalized_cost_mean = mean(m$penalized), coverage_mean = mean(m$cov),
                      p_meet_99 = mean(m$cov >= p$CovTarget - 1e-12), worst_mean = mean(m$worst),
                      worst_p90 = unname(quantile(m$worst, 0.9)), hours_over5_mean = mean(m$h5),
                      delay_p90 = unname(quantile(m$delay, 0.9)))

# ---------------------------------------------------------------------------
# Demand scenarios: 6 hours of the previous evening + warm-up day + measured day
# demand = forecast x (1 + day shock + hour noise)
# ---------------------------------------------------------------------------
hr  <- c(18:23, 0:23, 0:23)
Fv  <- F24[hr + 1]
day <- c(rep(1, 6), rep(2, 24), rep(3, 24))
cols <- 31:54                                 # the measured day
make_paths <- function(scale_err = 1, surge_p = 0, shift = 0, seed = 809) {
  set.seed(seed)
  shock <- matrix(rnorm(S * 3, 0, sdd * scale_err), S, 3)
  noise <- matrix(rnorm(S * 54, 0, 1), S, 54) * matrix(sdh[hr + 1] * scale_err, S, 54, byrow = TRUE)
  Dm <- matrix(Fv, S, 54, byrow = TRUE) * (1 + shock[, day] + noise)
  if (shift != 0) Dm[, cols] <- Dm[, cols] * (1 + shift)
  if (surge_p > 0) {                          # demand surge: +30% for 3 hours on day 2
    hit <- rbinom(S, 1, surge_p) == 1
    start <- sample(0:21, S, replace = TRUE)
    for (s in which(hit)) {
      j <- 30 + start[s] + 1:3
      Dm[s, j] <- Dm[s, j] * 1.3
    }
  }
  pmax(Dm, 0)
}
Dm <- make_paths()

pols <- c("Fixed fleet", "Reactive", "Static plan", "Adaptive plan")
res <- lapply(pols, function(pl) metrics(Dm, run_policy(Dm, Fv, hr, pl), cols))
names(res) <- pols
summary_tab <- t(sapply(res, summ))
summary_tab <- data.frame(policy = pols, summary_tab, row.names = NULL)
summary_tab$saving_vs_fixed <- 1 - summary_tab$gpu_cost_mean / summary_tab$gpu_cost_mean[1]
dir.create("output", showWarnings = FALSE)
write.csv(summary_tab, "output/sim_summary.csv", row.names = FALSE)
cat("\n=== 1,000 simulated days ===\n"); print(summary_tab, digits = 4)

# Histogram of daily GPU cost
br <- seq(3000, 5000, by = 100)
hist_tab <- data.frame(bin = paste0("$", format(head(br, -1), big.mark = ","), "-", format(br[-1], big.mark = ",")))
for (pl in pols) hist_tab[[pl]] <- as.numeric(table(cut(res[[pl]]$gpu_cost, br, right = FALSE)))
keep <- which(rowSums(hist_tab[, -1]) > 0)
hist_tab <- hist_tab[min(keep):max(keep), ]
write.csv(hist_tab, "output/sim_cost_hist.csv", row.names = FALSE)

# ---------------------------------------------------------------------------
# Efficient frontier: re-solved Solver plans for different buffers (from Excel)
# plus the best each current practice can do with its own knob
# ---------------------------------------------------------------------------
fr <- NULL
add_fr <- function(group, label, val, m) {
  s <- summ(m)
  fr <<- rbind(fr, data.frame(group = group, label = label, buffer_pct = val, gpu_cost_mean = s["gpu_cost_mean"],
                              coverage_mean = s["coverage_mean"], worst_p90 = s["worst_p90"], p_meet_99 = s["p_meet_99"],
                              row.names = NULL))
}
for (N in c(56, 60, 63, 66, 70)) {
  add_fr("Fixed fleet", paste0("Fixed fleet, N = ", N), N / p$FixedN - 1, metrics(Dm, run_policy(Dm, Fv, hr, "Fixed fleet", N = N), cols))
}
for (hh in c(0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.40)) {
  add_fr("Reactive", sprintf("Reactive, headroom %d%%", round(100 * hh)), hh, metrics(Dm, run_policy(Dm, Fv, hr, "Reactive", h = hh), cols))
}
for (z in sort(unique(pbb$z))) {
  pz <- pbb[pbb$z == z, ]; pz <- pz[order(pz$hour), ]
  bpct <- sum(pz$demand_plan) / sum(F24) - 1
  add_fr("Static plan", sprintf("Static plan, z = %.2f", z), bpct, metrics(Dm, run_policy(Dm, Fv, hr, "Static plan", planX = pz$x, planY = pz$y), cols))
  add_fr("Adaptive plan", sprintf("Adaptive plan, z = %.2f", z), bpct, metrics(Dm, run_policy(Dm, Fv, hr, "Adaptive plan", planX = pz$x, planY = pz$y), cols))
}
write.csv(fr, "output/sim_frontier.csv", row.names = FALSE)

# ---------------------------------------------------------------------------
# Sensitivity: lead time, forecast error, surges, level shift (e.g. Friday)
# ---------------------------------------------------------------------------
sens <- NULL
add_s <- function(sweep, setting, pl, m) {
  s <- summ(m)
  sens <<- rbind(sens, data.frame(sweep = sweep, setting = setting, policy = pl, gpu_cost_mean = s["gpu_cost_mean"],
                                  penalized_cost_mean = s["penalized_cost_mean"], coverage_mean = s["coverage_mean"],
                                  worst_p90 = s["worst_p90"], p_meet_99 = s["p_meet_99"], delay_p90 = s["delay_p90"], row.names = NULL))
}
for (L in 0:2) for (pl in c("Reactive", "Adaptive plan")) {
  add_s("GPU start-up lead time", paste(L, ifelse(L == 1, "hour (base)", "hours")), pl,
        metrics(Dm, run_policy(Dm, Fv, hr, pl, lead = L), cols))
}
for (k in c(0.5, 1, 1.5, 2)) {
  D2 <- make_paths(scale_err = k)
  for (pl in pols) add_s("Forecast error (x baseline s.d.)", paste0("x", k), pl, metrics(D2, run_policy(D2, Fv, hr, pl), cols))
}
for (sp in c(0, 0.25, 0.5)) {
  D2 <- make_paths(surge_p = sp)
  for (pl in pols) add_s("Chance of a 3-hour +30% surge", paste0(100 * sp, "%"), pl, metrics(D2, run_policy(D2, Fv, hr, pl), cols))
}
for (sh in c(-0.11, 0.05, 0.10)) {
  D2 <- make_paths(shift = sh)
  for (pl in pols) add_s("Whole day above/below forecast", sprintf("%+d%%", round(100 * sh)), pl, metrics(D2, run_policy(D2, Fv, hr, pl), cols))
}
write.csv(sens, "output/sim_sensitivity.csv", row.names = FALSE)
cat("\n=== Sensitivity ===\n"); print(sens, digits = 3)

# Value of a faster start-up (link to Startup_CPM): lead 0 vs lead 1
v <- sens[sens$sweep == "GPU start-up lead time", ]
fast <- data.frame(policy = c("Reactive", "Adaptive plan"),
                   penalized_cost_lead1 = v$penalized_cost_mean[v$setting == "1 hour (base)"],
                   penalized_cost_lead0 = v$penalized_cost_mean[v$setting == "0 hours"])
fast$value_per_day <- fast$penalized_cost_lead1 - fast$penalized_cost_lead0
write.csv(fast, "output/value_of_fast_start.csv", row.names = FALSE)
print(fast)

# ---------------------------------------------------------------------------
# Check against Excel: replay the real Wed 18:00 - Fri 23:00 path
# ---------------------------------------------------------------------------
hc <- read.csv("data/hourly_conv.csv")
hc$gpu <- p$Scale * (hc$input_tokens / p$PrefillTPS + hc$output_tokens / p$DecodeTPS) / 3600 / p$Util
idx <- c(which(hc$date == "2024-05-15" & hc$hour >= 18), which(hc$date == "2024-05-16"), which(hc$date == "2024-05-17"))
Da <- matrix(hc$gpu[idx], nrow = 1)
chk <- do.call(rbind, lapply(pols, function(pl) {
  m <- metrics(Da, run_policy(Da, Fv, hr, pl), cols)
  data.frame(policy = pl, gpu_cost = m$gpu_cost, coverage = m$cov, worst = m$worst, delay = m$delay)
}))
write.csv(chk, "output/backtest_check.csv", row.names = FALSE)
cat("\n=== Real Friday replay (compare with Excel Backtest_Fri) ===\n"); print(chk, digits = 4)
