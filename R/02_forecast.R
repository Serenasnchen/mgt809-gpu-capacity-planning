# =============================================================================
# MGT809 Final Project - GPU Capacity Planning for LLM Inference
# Step 2: Forecast hourly GPU workload with regression (cross-check of the
#         Excel "Forecast" sheet) and estimate the forecast-error model
#
# Input : data/hourly_conv.csv     (from 01_clean_aggregate.R)
#         data/model_inputs.csv    (exported from the Excel "Inputs" sheet)
# Output: output/forecast_model_comparison.csv
#         data/forecast_weekday.csv   (hour, forecast, hourly error sd)
#         data/error_model.csv        (day-level and hour-level error sd)
#
# Base R only. Run from the project folder.
# =============================================================================

inp <- read.csv("data/model_inputs.csv", stringsAsFactors = FALSE)
par <- setNames(as.numeric(inp$value), inp$name)

d <- read.csv("data/hourly_conv.csv", stringsAsFactors = FALSE)
# Workload in GPUs = (input tokens / prefill speed + output tokens / decode speed)
#                    / 3600 seconds / target utilization
d$gpu_need <- par["Scale"] * (d$input_tokens / par["PrefillTPS"] +
                              d$output_tokens / par["DecodeTPS"]) / 3600 / par["Util"]

train_days <- c("2024-05-13", "2024-05-14", "2024-05-15", "2024-05-16")  # Mon-Thu
test_day   <- "2024-05-17"                                              # Friday
tr <- d[d$date %in% train_days, ]
te <- d[d$date == test_day, ]

fourier <- function(h, K) {
  X <- NULL
  for (k in 1:K) X <- cbind(X, sin(2 * pi * k * h / 24), cos(2 * pi * k * h / 24))
  colnames(X) <- paste0(rep(c("sin", "cos"), K), rep(1:K, each = 2))
  X
}

mape <- function(a, f) mean(abs(a - f) / a) * 100
bias <- function(a, f) mean((a - f) / f) * 100

fit_predict <- function(model, train, newh) {
  if (model == "Hour-of-day means (23 dummies)") {
    m <- tapply(train$gpu_need, train$hour, mean)
    return(list(pred = as.numeric(m[as.character(newh)]), fit = as.numeric(m[as.character(train$hour)]), k = 24))
  }
  K <- as.integer(sub("Fourier K=", "", model))
  df <- data.frame(y = train$gpu_need, fourier(train$hour, K))
  fit <- lm(y ~ ., data = df)
  list(pred = as.numeric(predict(fit, newdata = data.frame(fourier(newh, K)))),
       fit = as.numeric(fitted(fit)), k = 2 * K + 1)
}

models <- c("Fourier K=2", "Fourier K=3", "Fourier K=4", "Hour-of-day means (23 dummies)")
out <- NULL
for (m in models) {
  f_in  <- fit_predict(m, tr, tr$hour)
  r2    <- 1 - sum((tr$gpu_need - f_in$fit)^2) / sum((tr$gpu_need - mean(tr$gpu_need))^2)
  # Leave-one-day-out cross-validation on the four training weekdays
  cv <- c()
  for (dd in train_days) {
    f_cv <- fit_predict(m, tr[tr$date != dd, ], tr$hour[tr$date == dd])
    cv <- c(cv, mape(tr$gpu_need[tr$date == dd], f_cv$pred))
  }
  f_te <- fit_predict(m, tr, te$hour)
  out <- rbind(out, data.frame(model = m, parameters = f_in$k, train_R2 = round(r2, 3),
                               train_MAPE = round(mape(tr$gpu_need, f_in$fit), 2),
                               CV_MAPE = round(mean(cv), 2),
                               Friday_MAPE = round(mape(te$gpu_need, f_te$pred), 2),
                               Friday_bias = round(bias(te$gpu_need, f_te$pred), 2)))
}
# Naive benchmark: "tomorrow looks like today" (Thursday's actual as Friday's forecast)
thu <- d[d$date == "2024-05-16", ]
naive_cv <- sapply(2:4, function(i) mape(tr$gpu_need[tr$date == train_days[i]],
                                         tr$gpu_need[tr$date == train_days[i - 1]]))
out <- rbind(out, data.frame(model = "Naive: same hour yesterday", parameters = 0, train_R2 = NA,
                             train_MAPE = NA, CV_MAPE = round(mean(naive_cv), 2),
                             Friday_MAPE = round(mape(te$gpu_need, thu$gpu_need), 2),
                             Friday_bias = round(bias(te$gpu_need, thu$gpu_need), 2)))
dir.create("output", showWarnings = FALSE)
write.csv(out, "output/forecast_model_comparison.csv", row.names = FALSE)
print(out)

# ---- Chosen model: Fourier K=4 (smooth daily cycle, 9 coefficients) ----
K <- 4
df <- data.frame(y = tr$gpu_need, fourier(tr$hour, K))
fit <- lm(y ~ ., data = df)
cat("\nChosen model coefficients (compare with Excel LINEST):\n"); print(round(coef(fit), 4))
fc <- as.numeric(predict(fit, newdata = data.frame(fourier(0:23, K))))

# ---- Forecast-error model (percentage errors on the training days) ----
tr$fc  <- fc[tr$hour + 1]
tr$err <- (tr$gpu_need - tr$fc) / tr$fc
day_mean <- tapply(tr$err, tr$date, mean)          # day-level shock ("busy day")
sd_day   <- sd(day_mean)
tr$within <- tr$err - day_mean[tr$date]            # hour-to-hour noise inside a day
# hourly noise sd, smoothed over a 3-hour window (hour-1, hour, hour+1)
sd_hour <- sapply(0:23, function(h) sd(tr$within[tr$hour %in% c((h + 23) %% 24, h, (h + 1) %% 24)]))
cat(sprintf("\nDay-level error sd = %.2f%%, average hour-level sd = %.2f%%\n",
            100 * sd_day, 100 * mean(sd_hour)))

write.csv(data.frame(hour = 0:23, forecast = round(fc, 4), sd_hour = round(sd_hour, 5),
                     friday_actual = round(te$gpu_need, 4)),
          "data/forecast_weekday.csv", row.names = FALSE)
write.csv(data.frame(name = c("sd_day", "sd_hour_avg", "sd_total"),
                     value = c(sd_day, mean(sd_hour), sqrt(sd_day^2 + mean(sd_hour^2)))),
          "data/error_model.csv", row.names = FALSE)
