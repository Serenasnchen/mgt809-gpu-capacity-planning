# =============================================================================
# MGT809 Final Project - GPU Capacity Planning for LLM Inference
# Step 1: Clean the Azure LLM Inference Trace 2024 and aggregate it by hour
#
# Input : data/raw/AzureLLMInferenceTrace_conv_1week.csv   (27.3M requests)
#         data/raw/AzureLLMInferenceTrace_code_1week.csv   (16.8M requests)
#         Download links are in README.md (files are too large to ship in the zip)
# Output: data/hourly_conv.csv, data/hourly_code.csv   (one row per hour)
#         data/tenmin_conv.csv                           (one row per 10 minutes)
#
# Base R only. Run from the project folder (open MGT809_GPU_Final.Rproj in
# RStudio, or setwd() to the folder that contains this R/ directory).
# Runtime: about 3-5 minutes because the conversation file is 1.1 GB.
# =============================================================================

aggregate_trace <- function(infile, chunk = 1e6) {
  con <- file(infile, open = "r")
  on.exit(close(con))
  readLines(con, n = 1)                       # skip the header row
  hourly <- NULL
  tenmin <- NULL
  n_total <- 0
  n_bad   <- 0
  repeat {
    # scan() keeps reading from where the last chunk stopped
    x <- scan(con, what = list(ts = "", ctx = 0, gen = 0), sep = ",",
              nmax = chunk, quiet = TRUE)
    if (length(x$ts) == 0) break
    ok <- !is.na(x$ctx) & !is.na(x$gen) & x$ctx >= 0 & x$gen >= 0
    n_bad   <- n_bad + sum(!ok)
    n_total <- n_total + length(x$ts)
    hour_key <- substr(x$ts[ok], 1, 13)       # "2024-05-12 00"  (UTC hour)
    ten_key  <- substr(x$ts[ok], 1, 15)       # "2024-05-12 00:0" (10-min bin)
    vals <- cbind(requests = 1, ctx = x$ctx[ok], gen = x$gen[ok])
    h <- rowsum(vals, hour_key)
    t <- rowsum(vals, ten_key)
    hourly <- if (is.null(hourly)) h else rowsum(rbind(hourly, h), c(rownames(hourly), rownames(h)))
    tenmin <- if (is.null(tenmin)) t else rowsum(rbind(tenmin, t), c(rownames(tenmin), rownames(t)))
    cat(sprintf("  read %10.0f rows\n", n_total))
  }
  cat(sprintf("Done: %.0f rows, %d dropped as invalid\n", n_total, n_bad))
  list(hourly = hourly, tenmin = tenmin)
}

to_frame <- function(m, key_len) {
  d <- data.frame(key = rownames(m), requests = m[, "requests"],
                  input_tokens = m[, "ctx"], output_tokens = m[, "gen"],
                  row.names = NULL, stringsAsFactors = FALSE)
  d <- d[order(d$key), ]
  stamp <- if (key_len == 13) paste0(d$key, ":00:00") else paste0(d$key, "0:00")
  d$utc  <- as.POSIXct(stamp, tz = "UTC")
  d$date <- format(d$utc, "%Y-%m-%d")
  d$weekday <- c("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday",
                 "Friday", "Saturday")[as.POSIXlt(d$utc)$wday + 1]   # locale-proof
  d$hour <- as.integer(format(d$utc, "%H"))
  d
}

dir.create("data", showWarnings = FALSE)

cat("Conversation trace\n")
conv <- aggregate_trace("data/raw/AzureLLMInferenceTrace_conv_1week.csv")
hourly_conv <- to_frame(conv$hourly, 13)
tenmin_conv <- to_frame(conv$tenmin, 14)
write.csv(hourly_conv[, c("date", "weekday", "hour", "requests", "input_tokens", "output_tokens")],
          "data/hourly_conv.csv", row.names = FALSE)
write.csv(tenmin_conv[, c("date", "hour", "key", "requests", "input_tokens", "output_tokens")],
          "data/tenmin_conv.csv", row.names = FALSE)

cat("Code trace\n")
code <- aggregate_trace("data/raw/AzureLLMInferenceTrace_code_1week.csv")
hourly_code <- to_frame(code$hourly, 13)
write.csv(hourly_code[, c("date", "weekday", "hour", "requests", "input_tokens", "output_tokens")],
          "data/hourly_code.csv", row.names = FALSE)

# Quick checks: number of days, hours per day, missing hours
cat("\nConversation trace: hours per day\n"); print(table(hourly_conv$date))
cat("Code trace: hours per day\n");          print(table(hourly_code$date))
