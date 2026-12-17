# =============================================================================
# MGT809 Final Project - GPU Capacity Planning for LLM Inference
# Step 5 (Ruiyan Ma): independent validation of the simulation results
#
# Rule: every policy setting is FROZEN at the value chosen in the original
# 1,000-day run (output/sim_promises.csv). Only the random demand days are new.
# No setting is re-tuned on the validation days (that would not be independent).
#
#   Part 1  New seed (2026), 10,000 simulated days, 17 frozen settings
#   Part 2  Ten more seeds (2027-2036) = 100,000 days, to measure Monte Carlo noise
#   Part 3  Stress / model-risk tests on the seed-2026 days
#   Part 3b Buffer needed to restore the strict promise under each stress
#   Part 4  (Correction check) re-select the cheapest setting on seed 2026,
#           then confirm it on the 100,000 days of Part 2
#   Part 5  Real Friday (May 17) replay of every frozen setting
#
# HOW TO RUN (from the project root, in ONE R session, base R only):
#   source("R/03_simulation.R")            # the team's standard run (~1 min)
#   source("R/05_independent_validation.R") # this file (about 3 minutes)
# It re-uses the team's own functions (make_paths logic, run_policy, run_z,
# metrics, summ), so the validation tests exactly the delivered model.
#
# Outputs: output/validation_independent.csv, output/validation_replications.csv,
#          output/validation_stress.csv, output/validation_stress_buffer_needed.csv,
#          output/validation_reselection.csv, output/validation_friday_all_settings.csv
#
# Cross-check: the same analysis was run in Python with an exact replica of
# R's random-number generator (validation_python/). Expected values are
# given in the comments ("expect: ..."). If your numbers match, R and Python agree.
# =============================================================================

if (!exists("run_policy", mode = "function") || !exists("prom") || !exists("pbb"))
  stop("Run source('R/03_simulation.R') first in this R session.")

S_val <- 10000

# Same demand model as make_paths() in 03_simulation.R, with extra (optional)
# stress switches. With the defaults, make_paths_v(1000, 809) is identical to
# the original make_paths() (checked).
make_paths_v <- function(S, seed, shift = 0, day_scale = 1, err = "iid", rho = 0.6) {
  set.seed(seed)
  shock <- matrix(rnorm(S * 3, 0, sdd * day_scale), S, 3)
  if (err == "laplace") {                      # heavy-tailed hour noise, same s.d.
    u <- runif(S * 54)
    z <- matrix(-sign(u - 0.5) * log(1 - 2 * abs(u - 0.5)) / sqrt(2), S, 54)
  } else {
    z <- matrix(rnorm(S * 54, 0, 1), S, 54)
  }
  if (err == "ar1") {                          # hour errors correlated over time, same s.d.
    for (j in 2:54) z[, j] <- rho * z[, j - 1] + sqrt(1 - rho^2) * z[, j]
  }
  noise <- z * matrix(sdh[hr + 1], S, 54, byrow = TRUE)
  Dm <- matrix(Fv, S, 54, byrow = TRUE) * (1 + shock[, day] + noise)
  if (shift != 0) Dm[, cols] <- Dm[, cols] * (1 + shift)
  pmax(Dm, 0)
}
stopifnot(isTRUE(all.equal(make_paths_v(1000, 809), make_paths(), tolerance = 0)))

wilson <- function(k, n, zc = qnorm(0.975)) {  # 95% Wilson interval for a share
  ph <- k / n; den <- 1 + zc^2 / n
  c0 <- (ph + zc^2 / (2 * n)) / den
  h  <- zc * sqrt(ph * (1 - ph) / n + zc^2 / (4 * n^2)) / den
  c(c0 - h, c0 + h)
}

# ---- the frozen settings ---------------------------------------------------
short_name <- c("99% of the work on average" = "Mean 99%",
                "99% on at least 9 days in 10" = "Daily 99% on 9/10 days",
                "99% AND no hour >5% short, 9 days in 10" = "Joint (99% + hour<=5%) on 9/10 days")
SET <- data.frame(promise = unname(short_name[prom$promise]), group = prom$group, label = prom$label,
                  knob = prom$knob, orig_cost = prom$gpu_cost_mean, orig_cov = prom$coverage_mean,
                  orig_p99 = prom$p_meet_99, orig_both = prom$p_meet_both, stringsAsFactors = FALSE)
fa2 <- fr[fr$label == "Adaptive plan, z = 2.00", ]
SET <- rbind(SET, data.frame(promise = "Joint (99% + hour<=5%) on 9/10 days", group = "Adaptive plan",
                             label = "z = 2 (extra check)", knob = 2, orig_cost = fa2$gpu_cost_mean,
                             orig_cov = fa2$coverage_mean, orig_p99 = fa2$p_meet_99, orig_both = fa2$p_meet_both))
st0 <- summary_tab
for (b in list(c("Base Adaptive (GRG buffer)", "Adaptive plan"), c("Base Static (GRG buffer)", "Static plan"),
               c("Fixed fleet", "Fixed fleet"), c("Reactive", "Reactive"))) {
  r <- st0[st0$policy == b[2], ]
  SET <- rbind(SET, data.frame(promise = "Base policies (README table)", group = b[1],
                               label = switch(b[2], "Fixed fleet" = "N = 66 (peak)", "Reactive" = "Evo-tuned h = 5%",
                                              "GRG buffer (avg 3.9%)"),
                               knob = switch(b[2], "Fixed fleet" = 66, "Reactive" = p$ReactH, NA),
                               orig_cost = r$gpu_cost_mean, orig_cov = r$coverage_mean,
                               orig_p99 = r$p_meet_99, orig_both = r$p_meet_both))
}

run_setting <- function(D, group, knob) {
  switch(group,
         "Adaptive plan" = run_z(D, "Adaptive plan", knob),
         "Static plan"   = run_z(D, "Static plan", knob),
         "Fixed fleet"   = run_policy(D, Fv, hr, "Fixed fleet", N = knob),
         "Reactive"      = run_policy(D, Fv, hr, "Reactive", h = knob),
         "Base Adaptive (GRG buffer)" = run_policy(D, Fv, hr, "Adaptive plan"),
         "Base Static (GRG buffer)"   = run_policy(D, Fv, hr, "Static plan"),
         stop("unknown group"))
}

evaluate <- function(D) {
  do.call(rbind, lapply(seq_len(nrow(SET)), function(i) {
    m <- metrics(D, run_setting(D, SET$group[i], SET$knob[i]), cols)
    s <- summ(m); n <- nrow(m)
    ci99 <- wilson(round(s[["p_meet_99"]] * n), n); cib <- wilson(round(s[["p_meet_both"]] * n), n)
    data.frame(gpu_cost_mean = s[["gpu_cost_mean"]], coverage_mean = s[["coverage_mean"]],
               p_meet_99 = s[["p_meet_99"]], p99_lo = ci99[1], p99_hi = ci99[2],
               p_meet_both = s[["p_meet_both"]], both_lo = cib[1], both_hi = cib[2],
               worst_p90 = s[["worst_p90"]], delay_p90 = s[["delay_p90"]], n = n)
  }))
}

# ---- Part 1: seed 2026, 10,000 days -----------------------------------------
cat("\nPart 1: 10,000 new days (seed 2026), settings frozen ...\n")
D1 <- make_paths_v(S_val, 2026)
val <- cbind(SET, evaluate(D1))
# expect (joint rate): Adaptive z=1.75 0.9212 | Static z=2 0.9469 | Fixed N=63 0.9421 | Reactive 37% 0.9184 | Adaptive z=2 0.9496
# expect (daily rate): Adaptive z=1 0.9510 | Static z=1.5 0.9320 | Fixed N=60 0.9293 | Reactive 23% 0.9064

# ---- Part 2: ten more seeds = 100,000 days ----------------------------------
cat("Part 2: 10 more seeds x 10,000 days ...\n")
reps <- do.call(rbind, lapply(2027:2036, function(sd) {
  e <- evaluate(make_paths_v(S_val, sd)); e$seed <- sd; e$row <- seq_len(nrow(e)); e
}))
agg <- function(v, f) as.numeric(tapply(reps[[v]], reps$row, f))
val$rep_cost <- agg("gpu_cost_mean", mean); val$rep_cov <- agg("coverage_mean", mean)
val$rep_p99 <- agg("p_meet_99", mean);      val$rep_p99_min <- agg("p_meet_99", min); val$rep_p99_max <- agg("p_meet_99", max)
val$rep_both <- agg("p_meet_both", mean);   val$rep_both_min <- agg("p_meet_both", min); val$rep_both_max <- agg("p_meet_both", max)
# expect rep_both: Adaptive z=1.75 0.9249 (range 0.9196-0.9281) | Static z=2 0.9461

val$verdict <- ""
for (i in seq_len(nrow(val))) {
  pr <- val$promise[i]
  if (pr == "Mean 99%")                 { new <- val$coverage_mean[i]; rep <- val$rep_cov[i];  thr <- 0.99; lo <- NA; hi <- NA }
  else if (pr == "Daily 99% on 9/10 days") { new <- val$p_meet_99[i]; rep <- val$rep_p99[i]; thr <- 0.90; lo <- val$p99_lo[i]; hi <- val$p99_hi[i] }
  else if (grepl("^Joint", pr))         { new <- val$p_meet_both[i]; rep <- val$rep_both[i]; thr <- 0.90; lo <- val$both_lo[i]; hi <- val$both_hi[i] }
  else next
  val$verdict[i] <- if (new >= thr && rep >= thr && (is.na(lo) || lo >= thr)) "PASS (robust)" else
                    if (new >= thr && rep >= thr) "PASS (marginal: CI touches target)" else
                    if (new < thr && rep < thr && (is.na(hi) || hi < thr)) "FAIL" else "BORDERLINE"
}
ci_txt <- function(x) sapply(x, function(b) { w <- wilson(round(b * 1000), 1000); sprintf("%.3f-%.3f", w[1], w[2]) })
val$orig_both_ci <- ci_txt(val$orig_both); val$orig_p99_ci <- ci_txt(val$orig_p99)
write.csv(val, "output/validation_independent.csv", row.names = FALSE)
write.csv(reps, "output/validation_replications.csv", row.names = FALSE)

# ---- Part 3: stress / model-risk tests (seed-2026 days) ---------------------
cat("Part 3: stress tests ...\n")
stress_cfg <- list("Same error model (seed 2026)" = list(),
                   "Whole day +5% above forecast" = list(shift = 0.05),
                   "Whole day -11% (Friday-like)" = list(shift = -0.11),
                   "Day-level error s.d. x1.5" = list(day_scale = 1.5),
                   "Hour errors autocorrelated (rho = 0.6)" = list(err = "ar1"),
                   "Hour errors heavy-tailed (Laplace)" = list(err = "laplace"))
keep <- which(SET$promise != "Base policies (README table)")
stress_v <- NULL
for (nm in names(stress_cfg)) {
  Dx <- do.call(make_paths_v, c(list(S = S_val, seed = 2026), stress_cfg[[nm]]))
  for (i in keep) {
    s <- summ(metrics(Dx, run_setting(Dx, SET$group[i], SET$knob[i]), cols))
    stress_v <- rbind(stress_v, data.frame(scenario = nm, promise = SET$promise[i], group = SET$group[i],
                                           label = SET$label[i], gpu_cost_mean = s[["gpu_cost_mean"]],
                                           coverage_mean = s[["coverage_mean"]], p_meet_99 = s[["p_meet_99"]],
                                           p_meet_both = s[["p_meet_both"]], worst_p90 = s[["worst_p90"]]))
  }
}
write.csv(stress_v, "output/validation_stress.csv", row.names = FALSE)
# expect joint rate, Adaptive z=1.75: +5% 0.804 | -11% 0.977 | day s.d. x1.5 0.862 | AR(1) 0.926 | Laplace 0.865

# ---- Part 3b: which buffer restores the strict promise under each stress? ---
# (ported to R from the Python replica, validation_python/extra_stress.py; same seed-2026 days)
cat("Part 3b: buffer needed under stress ...\n")
need <- NULL
for (nm in c("Day-level error s.d. x1.5", "Hour errors heavy-tailed (Laplace)", "Whole day +5% above forecast")) {
  Dx <- do.call(make_paths_v, c(list(S = S_val, seed = 2026), stress_cfg[[nm]]))
  add_n <- function(g, k, r) {
    s <- summ(metrics(Dx, r, cols))
    need <<- rbind(need, data.frame(scenario = nm, group = g, knob = k, gpu_cost_mean = s[["gpu_cost_mean"]],
                                    p_meet_99 = s[["p_meet_99"]], p_meet_both = s[["p_meet_both"]]))
  }
  zz <- sort(unique(pbb$z)); zz <- zz[zz >= 1.5]
  for (g in c("Adaptive plan", "Static plan")) for (z in zz) add_n(g, z, run_z(Dx, g, z))
  for (N in 60:p$ClusterCap) add_n("Fixed fleet", N, run_policy(Dx, Fv, hr, "Fixed fleet", N = N))
}
write.csv(need, "output/validation_stress_buffer_needed.csv", row.names = FALSE)
# expect cheapest setting meeting both rules on >= 90% of days:
#   day s.d. x1.5 -> Adaptive z=2.125 ($3,976), Static z=2.125 ($3,927), Fixed 64 GPUs
#   Laplace       -> Adaptive z=2 ($3,943), Static z=2.125 ($3,927), Fixed 63 GPUs
#   whole day +5% -> Adaptive z=2.125 ($4,137), Static not reached up to z=2.5, Fixed 66 GPUs

# ---- Part 4: correction check (re-select on seed 2026, confirm on 100,000 days)
cat("Part 4: re-selection check (this is the slow part) ...\n")
grid_eval <- function(D) {
  g <- NULL
  add <- function(gr, k, m) { s <- summ(m)
    g <<- rbind(g, data.frame(group = gr, knob = k, gpu_cost_mean = s[["gpu_cost_mean"]],
                              coverage_mean = s[["coverage_mean"]], p_meet_99 = s[["p_meet_99"]],
                              p_meet_both = s[["p_meet_both"]])) }
  for (N in 40:p$ClusterCap) add("Fixed fleet", N, metrics(D, run_policy(D, Fv, hr, "Fixed fleet", N = N), cols))
  for (hh in seq(0, 0.6, by = 0.01)) add("Reactive", hh, metrics(D, run_policy(D, Fv, hr, "Reactive", h = hh), cols))
  for (z in sort(unique(pbb$z))) for (gr in c("Static plan", "Adaptive plan")) add(gr, z, metrics(D, run_z(D, gr, z), cols))
  g
}
gA <- grid_eval(D1)
DB <- do.call(rbind, lapply(2027:2036, function(sd) make_paths_v(S_val, sd)))
gB <- grid_eval(DB); rm(DB)
rules <- list("Mean 99%" = function(d) d$coverage_mean >= p$CovTarget - 1e-12,
              "Daily 99% on 9/10 days" = function(d) d$p_meet_99 >= 0.9,
              "Joint (99% + hour<=5%) on 9/10 days" = function(d) d$p_meet_both >= 0.9)
metric_of <- function(pr, d) if (pr == "Mean 99%") d$coverage_mean else if (pr == "Daily 99% on 9/10 days") d$p_meet_99 else d$p_meet_both
resel <- NULL
for (pr in names(rules)) for (gr in c("Adaptive plan", "Static plan", "Fixed fleet", "Reactive")) {
  dA <- gA[gA$group == gr, ]; okA <- dA[rules[[pr]](dA), ]; bA <- okA[which.min(okA$gpu_cost_mean), ]
  bB <- gB[gB$group == gr & abs(gB$knob - bA$knob) < 1e-9, ]
  o <- SET[SET$promise == pr & SET$group == gr & !grepl("extra", SET$label), ]
  resel <- rbind(resel, data.frame(promise = pr, group = gr, original_knob = o$knob, original_cost = o$orig_cost,
                                   reselected_knob = bA$knob, reselected_cost_A = bA$gpu_cost_mean,
                                   metric_A = metric_of(pr, bA), confirm_cost_B = bB$gpu_cost_mean,
                                   metric_B = metric_of(pr, bB)))
}
resel$saving_vs_matched_fixed_B <- NA
for (pr in names(rules)) {
  i <- resel$promise == pr
  resel$saving_vs_matched_fixed_B[i] <- 1 - resel$confirm_cost_B[i] / resel$confirm_cost_B[i & resel$group == "Fixed fleet"]
}
write.csv(resel, "output/validation_reselection.csv", row.names = FALSE)
# expect: Daily -> Adaptive z=0.875 ($3,702), Static z=1.375 ($3,763.5); Joint -> Adaptive z=1.75 ($3,893),
#         Static z=1.875 ($3,871.5), Fixed N=63, Reactive 35%

# ---- Part 5: real Friday replay of every frozen setting ---------------------
fri <- do.call(rbind, lapply(seq_len(nrow(SET)), function(i) {
  r <- run_setting(Da, SET$group[i], SET$knob[i]); m <- metrics(Da, r, cols)
  miss <- pmax(0, 1 - r$x[1, cols] / Da[1, cols])
  data.frame(promise = SET$promise[i], group = SET$group[i], label = SET$label[i], gpu_cost = m$gpu_cost,
             coverage = m$cov, worst = m$worst,
             worst_hour_utc = if (max(miss) > 0) hr[cols][which.max(miss)] else NA,
             hours_over5 = m$h5, daily_ok = m$cov >= p$CovTarget - 1e-12,
             both_ok = m$cov >= p$CovTarget - 1e-12 && m$worst <= p$HourCap + 1e-12)
}))
write.csv(fri, "output/validation_friday_all_settings.csv", row.names = FALSE)
# expect: Adaptive z=1 $3,459.00, 99.45%, worst 7.01% at 00:00 UTC; Adaptive z=1.75 $3,625.50; Static z=2 $3,898.50

# ---- print the main table ---------------------------------------------------
show <- val[val$promise != "Base policies (README table)",
            c("promise", "group", "label", "orig_both", "p_meet_both", "both_lo", "both_hi", "rep_both",
              "orig_p99", "p_meet_99", "rep_p99", "verdict")]
cat("\n=== Independent validation: frozen settings on new days ===\n"); print(show, digits = 3, row.names = FALSE)
cat("\n=== Correction check: cheapest setting re-selected on seed 2026, confirmed on 100,000 days ===\n")
print(resel, digits = 4, row.names = FALSE)
