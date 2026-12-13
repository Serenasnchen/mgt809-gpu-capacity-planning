# Writes the recommendation and decision-rule text (with numbers pulled from the results)
# into _build/text.json. Run after the Excel solve, the sweeps and R/03_simulation.R.
import csv, json, os
B = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(B)
def rcsv(p): return list(csv.DictReader(open(os.path.join(ROOT, p), encoding="utf-8")))
summ = {r["policy"]: r for r in rcsv("output/sim_summary.csv")}
sens = rcsv("output/sim_sensitivity.csv")
front = rcsv("output/sim_frontier.csv")
chk = {r["policy"]: r for r in rcsv("output/backtest_check.csv")}
sw_plan = rcsv("output/excel_sweeps_plan.csv")
sw_src = rcsv("output/excel_sweeps_sourcing.csv")
fast = {r["policy"]: r for r in rcsv("output/value_of_fast_start.csv")}
f = lambda x: float(x)
usd = lambda x: f"${f(x):,.0f}"
pct = lambda x, d=1: f"{100*f(x):.{d}f}%"

fx, re_, st, ad = summ["Fixed fleet"], summ["Reactive"], summ["Static plan"], summ["Adaptive plan"]
save_fx = f(fx["gpu_cost_mean"]) - f(ad["gpu_cost_mean"])
save_re = f(re_["gpu_cost_mean"]) - f(ad["gpu_cost_mean"])
def s_get(sweep, setting, pol, key):
    for r in sens:
        if r["sweep"] == sweep and r["setting"] == setting and r["policy"] == pol: return f(r[key])
def fr_get(label, key):
    for r in front:
        if r["label"] == label: return f(r[key])
z1 = next((r for r in front if r["label"].startswith("Adaptive plan, z = 1.00")), None)
z2 = next((r for r in front if r["label"].startswith("Adaptive plan, z = 2.00")), None)

re_eq = next((r for r in front if r["group"] == "Reactive" and f(r["coverage_mean"]) >= f(ad["coverage_mean"])), None)
rec = [
    f"Plan tomorrow with Solver, then adjust every hour. Each evening, solve Plan_MILP on the regression forecast plus the GRG safety buffer (~{pct(json.load(open(os.path.join(B,'excel_extra.json')))['grg_starts'][-1]['avg_buffer'])} on average). During the day, rescale the remaining plan by actual/forecast demand of the last 6 hours ('adaptive plan').",
    f"Versus a fixed fleet sized for the peak (current practice A): {usd(save_fx)} less GPU cost per day ({pct(f(ad['saving_vs_fixed']),0)}), about ${save_fx*365/1e3:,.0f}k per year for one 72-GPU cluster if every day looked like this test week (same demand pattern and prices), while still serving {pct(ad['coverage_mean'])} of the workload on average.",
    f"Versus the best reactive autoscaler we could tune (current practice B, Evolutionary solver): {usd(save_re)} less per day AND better service - coverage {pct(ad['coverage_mean'])} vs {pct(re_['coverage_mean'])}, worst-hour shortfall {pct(ad['worst_p90'],0)} vs {pct(re_['worst_p90'],0)} on a bad day (90th pct), because the plan starts GPUs BEFORE the 00:00 UTC jump and the morning ramp."
    + (f" To reach the same coverage, the reactive rule needs {pct(f(re_eq['buffer_pct']),0)} headroom and {usd(re_eq['gpu_cost_mean'])}/day ({usd(f(re_eq['gpu_cost_mean']) - f(ad['gpu_cost_mean']))} more)." if re_eq else ""),
    (f"Pick the safety buffer by how strict the service promise is (1,000 simulated days). '99% on average': the base plan above, {usd(ad['gpu_cost_mean'])}/day, but only {pct(ad['p_meet_99'],0)} of days reach 99% and the worst hour is {pct(ad['worst_p90'],0)} short on a bad day. "
     f"'99% on at least 9 days in 10': buffer z = 1.0 (~{pct(f(z1['buffer_pct']),0)}), {usd(z1['gpu_cost_mean'])}/day, {pct(f(z1['p_meet_99']),0)} of days. "
     f"'...and no hour more than 5% short on 9 days in 10': z = 2.0 (~{pct(f(z2['buffer_pct']),0)}), {usd(z2['gpu_cost_mean'])}/day, worst hour {pct(f(z2['worst_p90']),1)}, still {pct(1 - f(z2['gpu_cost_mean'])/f(fx['gpu_cost_mean']),0)} below the fixed fleet. "
     f"Our default for a customer-facing service is z = 1.0: {usd(f(z1['gpu_cost_mean']) - f(ad['gpu_cost_mean']))} more per day buys far more reliable days.") if (z1 and z2) else "",
]
inp = {r["name"]: r["value"] for r in rcsv("data/model_inputs.csv")}
rp2 = next((r for r in sw_src if r["sweep"] == "Reserved price ($/GPU-h)" and abs(f(r["setting"]) - f(inp["PriceRes"])) < 1e-9), None)
if rp2 and f(rp2["signed"]) > 0.5:
    fixed_res = f(inp["FixedN"]) * 24 * f(inp["PriceRes"])
    rec.append(f"Contract layer: if a 24-hour reserved price of ${f(inp['PriceRes']):.2f}/GPU-hour (vs ${f(inp['PriceGPU']):.2f} on-demand) is available, reserve {f(rp2['reserved']):.0f} GPUs for the base load and plan only the layer above it: {usd(rp2['cost'])} per day in the Sourcing model, {pct(f(rp2['saving']),0)} below the all-on-demand plan and {pct(1 - f(rp2['cost'])/fixed_res,0)} below a fixed {f(inp['FixedN']):.0f}-GPU fleet on the same contract ({usd(fixed_res)}).")
rec = [r for r in rec if r]

rules = []
l0r = s_get("GPU start-up lead time", "0 hours", "Reactive", "penalized_cost_mean"); l1r = s_get("GPU start-up lead time", "1 hour (base)", "Reactive", "penalized_cost_mean")
rules.append(("GPUs could start within minutes (lead time 0) instead of ~1 hour",
              f"Reactive autoscaling improves by {usd(f(fast['Reactive']['value_per_day']))}/day (GPU cost + shortfall penalty) but the planned approach still wins; faster start-up is worth only {usd(f(fast['Adaptive plan']['value_per_day']))}/day once you plan ahead.",
              "Sim, lead-time sweep"))
m10_s = s_get("Whole day above/below forecast", "+10%", "Static plan", "coverage_mean"); m10_a = s_get("Whole day above/below forecast", "+10%", "Adaptive plan", "coverage_mean")
m11_s = s_get("Whole day above/below forecast", "-11%", "Static plan", "gpu_cost_mean"); m11_a = s_get("Whole day above/below forecast", "-11%", "Adaptive plan", "gpu_cost_mean")
rules.append(("The whole day runs above or below the forecast (e.g. Friday was 11% below)",
              f"Never run the static plan alone: at +10% its coverage falls to {pct(m10_s)} (adaptive: {pct(m10_a)}); at -11% adaptive saves {usd(m11_s-m11_a)}/day by shutting GPUs down.",
              "Sim, level-shift sweep; Backtest_Fri"))
e2a = s_get("Forecast error (x baseline s.d.)", "x2", "Adaptive plan", "coverage_mean"); e2f = s_get("Forecast error (x baseline s.d.)", "x2", "Fixed fleet", "coverage_mean")
rules.append(("Forecast errors double (new product launch, holiday)",
              f"Adaptive plan coverage drops to {pct(e2a)}: raise the buffer z (frontier) or keep a larger floor; the fixed fleet ({pct(e2f)}) only makes sense if this persists and money is no object.",
              "Sim, forecast-error sweep"))
def sweep_rows(name, data): return [r for r in data if r["sweep"] == name]
ms = sweep_rows("Max GPU starts per hour", sw_plan)
if ms:
    c3 = next((r for r in ms if f(r["setting"]) == 3), None); c10 = next((r for r in ms if f(r["setting"]) == 10), None); c6 = next((r for r in ms if f(r["setting"]) == 6), None)
    if c3 and c6 and c10:
        rules.append(("The cloud lets us start more (or fewer) GPUs per hour",
                      f"At 3 starts/hour the plan costs {usd(c3['cost'])}/day, at 6 {usd(c6['cost'])}, at 10 {usd(c10['cost'])}: above about 5 starts/hour the limit hardly matters, because the plan already pre-warms GPUs an hour before each ramp; a tighter limit just forces earlier pre-warming.",
                      "Sensitivity A (Solver re-solves)"))
hc = sweep_rows("Hourly shortfall cap", sw_plan)
if hc:
    h100 = next((r for r in hc if abs(f(r["setting"]) - 1.0) < 1e-9), None); h1 = next((r for r in hc if abs(f(r["setting"]) - 0.01) < 1e-9), None)
    if h100 and h1:
        rules.append(("Management tightens the hourly rule (no hour more than 1% short)",
                      f"Cost rises only from {usd(h100['cost'])} (no hourly rule) to {usd(h1['cost'])} per day: protecting every hour is cheap, so keep the hourly measure.",
                      "Sensitivity A; MaxMin"))
rp = sweep_rows("Reserved price ($/GPU-h)", sw_src)
if rp:
    pts = "; ".join(f"${f(r['setting']):.2f}: {f(r['reserved']):.0f} GPUs, {pct(f(r['saving']),0)} saving" if f(r["signed"]) > 0.5
                    else f"${f(r['setting']):.2f}: no contract" for r in rp)
    rules.append(("Reserved (committed) GPU prices change",
                  f"The reserved layer shrinks as its price rises ({pts}). Sign for the base load while reserved GPUs cost clearly less than on-demand; near price parity the contract adds almost nothing.",
                  "Sourcing (binary contract), re-solved"))
ap = sweep_rows("API overflow price ($/GPU-h)", sw_src)
if ap:
    used = [r for r in ap if f(r["api"]) > 0.5]
    lo = min(f(r["setting"]) for r in ap)
    if used:
        txt = (f"Outsourcing peaks barely pays: even at ${max(f(r['setting']) for r in used):.2f}/GPU-hour the model sends only "
               f"{max(f(r['api']) for r in used):.1f} GPU-hours/day to the API; at higher prices none. Pre-warming GPUs is cheaper than buying overflow.")
    else:
        txt = f"Even at ${lo:.2f}/GPU-hour the model sends nothing to the API: pre-warming GPUs is cheaper than buying overflow."
    rules.append(("An external API offers overflow capacity", txt, "Sourcing, re-solved"))
json.dump({"recommendation": rec, "rules": rules}, open(os.path.join(B, "text.json"), "w", encoding="utf-8"), indent=1)
print("\n".join(rec)); print(); [print(r) for r in rules]
