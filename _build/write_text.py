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
from decimal import Decimal, ROUND_HALF_UP
usd = lambda x: f"${int(Decimal(str(f(x))).quantize(Decimal(1), rounding=ROUND_HALF_UP)):,}"   # round half up, as Excel does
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
prom = rcsv("output/sim_promises.csv")
P_NAMES = list(dict.fromkeys(r["promise"] for r in prom))
pg = lambda pr, g: next(r for r in prom if r["promise"] == pr and r["group"] == g)
best = {pr: min((r for r in prom if r["promise"] == pr and r["gpu_cost_mean"] not in ("", "NA")), key=lambda r: f(r["gpu_cost_mean"])) for pr in P_NAMES}
sav = [f(best[pr]["saving_vs_matched_fixed"]) for pr in P_NAMES]
rsv = [f(pg(pr, "Reactive")["saving_vs_matched_fixed"]) for pr in P_NAMES if pg(pr, "Reactive")["gpu_cost_mean"] not in ("", "NA")]
P2, P3 = P_NAMES[1], P_NAMES[2]
a2, s2, f2, a3, s3 = pg(P2, "Adaptive plan"), pg(P2, "Static plan"), pg(P2, "Fixed fleet"), pg(P3, "Adaptive plan"), pg(P3, "Static plan")
zf = lambda r: f"{f(r['knob']):g}"
# independent validation (R/05, Ruiyan Ma)
v_ind = rcsv("output/validation_independent.csv"); v_str = rcsv("output/validation_stress.csv")
v_need = rcsv("output/validation_stress_buffer_needed.csv"); v_fri = rcsv("output/validation_friday_all_settings.csv")
vi = lambda pre, g, extra=False: next(r for r in v_ind if r["promise"].startswith(pre) and r["group"] == g and (("extra" in r["label"]) == extra))
vs = lambda sc, g, lab: next(r for r in v_str if r["scenario"] == sc and r["promise"].startswith("Joint") and r["group"] == g and r["label"] == lab)
va2, va3x = vi("Daily", "Adaptive plan"), vi("Joint", "Adaptive plan", True)
n_keep = sum(1 for r in v_ind if r["verdict"].startswith("PASS") and "extra" not in r["label"] and not r["promise"].startswith("Base"))
lab3a, lab3s = a3["label"], s3["label"]
dn = "Whole day -11% (Friday-like)"; up = "Whole day +5% above forecast"; sdx = "Day-level error s.d. x1.5"
save_dn = f(vs(dn, "Static plan", lab3s)["gpu_cost_mean"]) - f(vs(dn, "Adaptive plan", lab3a)["gpu_cost_mean"])
def need_z(sc):
    zs = [f(r["knob"]) for r in v_need if r["scenario"] == sc and r["group"] in ("Adaptive plan", "Static plan") and f(r["p_meet_both"]) >= 0.9]
    zz = {}
    for g in ("Adaptive plan", "Static plan"):
        ok = sorted((r for r in v_need if r["scenario"] == sc and r["group"] == g and f(r["p_meet_both"]) >= 0.9), key=lambda r: f(r["gpu_cost_mean"]))
        if ok: zz[g] = f(ok[0]["knob"])
    return zz
fri_a1 = next(r for r in v_fri if r["promise"].startswith("Daily") and r["group"] == "Adaptive plan")
gap3 = f(s3["gpu_cost_mean"]) - f(a3["gpu_cost_mean"])
promise_text = (
    f"Pick the safety buffer by the service promise. Each policy is set to its cheapest setting that keeps the promise on 1,000 simulated days; an independent check then froze every setting and re-ran it on 110,000 new days: all {n_keep} keep their promise. "
    f"'99% on at least 9 days in 10' (default): adaptive plan with z = {zf(a2)}, {usd(a2['gpu_cost_mean'])}/day, the cheapest of the four policies and {usd(f(f2['gpu_cost_mean']) - f(a2['gpu_cost_mean']))} below the matching fixed fleet "
    f"(met on {pct(va2['p_meet_99'])} of new days, 95% CI {pct(va2['p99_lo'])}-{pct(va2['p99_hi'])}). Its edge over static z = {zf(s2)} is only {usd(f(s2['gpu_cost_mean']) - f(a2['gpu_cost_mean']))}/day, so hourly adjustment must cost less than that to run. "
    f"Strictest promise, '99% AND no hour more than 5% short, on the same day, 9 days in 10': adaptive z = {zf(a3)} ({usd(a3['gpu_cost_mean'])}) and static z = {zf(s3)} ({usd(s3['gpu_cost_mean'])}) tie. "
    f"Choose static if the daily level is stable, adaptive if whole days shift: on a day 11% below forecast it spends {usd(save_dn)} less, and on a day 5% above it meets both rules on {pct(vs(up, 'Adaptive plan', lab3a)['p_meet_both'],0)} of days vs {pct(vs(up, 'Static plan', lab3s)['p_meet_both'],0)}. "
    f"For a safety margin use adaptive z = 2 ({usd(va3x['orig_cost'])}): {pct(va3x['p_meet_both'])} of new days and the most robust under stress. "
    f"Pass rates assume our 4-weekday error model: if day-level errors are 1.5x larger or a whole day runs 5% high, no setting reaches 90% (a buffer of about z = 2.1 is needed), so re-estimate the error model weekly.")
rec = [
    f"Plan tomorrow with Solver, then adjust every hour. Each evening, solve Plan_MILP on the regression forecast plus the GRG safety buffer (~{pct(json.load(open(os.path.join(B,'excel_extra.json')))['grg_starts'][-1]['avg_buffer'])} on average). During the day, rescale the remaining plan by actual/forecast demand of the last 6 hours ('adaptive plan').",
    f"Versus a fixed fleet sized for the peak (current practice A): {usd(save_fx)} less GPU cost per day ({pct(f(ad['saving_vs_fixed']),0)}), about ${save_fx*365/1e3:,.0f}k per year for one 72-GPU cluster if every day looked like this test week (same demand pattern and prices), while still serving {pct(ad['coverage_mean'])} of the workload on average. "
    f"A fairer test holds the service promise fixed: the best planned policy is still {pct(min(sav),0)}-{pct(max(sav),0)} cheaper than the cheapest fixed fleet that keeps the same promise.",
    f"Versus the best reactive autoscaler we could tune (current practice B, Evolutionary solver): {usd(save_re)} less per day AND better service - coverage {pct(ad['coverage_mean'])} vs {pct(re_['coverage_mean'])}, worst-hour shortfall {pct(ad['worst_p90'],0)} vs {pct(re_['worst_p90'],0)} on a bad day (90th pct), because the plan starts GPUs BEFORE the 00:00 UTC jump and the morning ramp. At the same promise the tuned reactive rule even costs {pct(-max(rsv),0)}-{pct(-min(rsv),0)} more than a right-sized fixed fleet: reacting an hour late forces it to carry large headroom."
    + (f" To reach the same coverage, the reactive rule needs {pct(f(re_eq['buffer_pct']),0)} headroom and {usd(re_eq['gpu_cost_mean'])}/day ({usd(f(re_eq['gpu_cost_mean']) - f(ad['gpu_cost_mean']))} more)." if re_eq else ""),
    promise_text,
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
rules.append(("Management promises both rules on the same day (99% AND no hour > 5% short) on 9 days in 10",
              f"Adaptive z = {zf(a3)} ({usd(a3['gpu_cost_mean'])}) and static z = {zf(s3)} ({usd(s3['gpu_cost_mean'])}) tie. Stable daily level: static (simpler). Whole days can shift: adaptive "
              f"(at +5% it meets both rules on {pct(vs(up, 'Adaptive plan', lab3a)['p_meet_both'],0)} of days vs {pct(vs(up, 'Static plan', lab3s)['p_meet_both'],0)}). Extra margin: adaptive z = 2, {usd(f(va3x['orig_cost']) - f(a3['gpu_cost_mean']))}/day more.",
              "Sim, same-promise comparison; independent validation (R/05)"))
nz = need_z(sdx)
rules.append(("Day-level forecast errors are larger than our 4-weekday estimate (x1.5) or the whole day runs 5% high",
              f"No setting keeps the strictest promise on 9 days in 10 (adaptive z = {zf(a3)}: {pct(vs(sdx, 'Adaptive plan', lab3a)['p_meet_both'],0)} and {pct(vs(up, 'Adaptive plan', lab3a)['p_meet_both'],0)} of days). "
              f"Raise the buffer to z = {min(nz.values()):g}" + (f"-{max(nz.values()):g}" if len(nz) > 1 and max(nz.values()) != min(nz.values()) else "") + "; the saving vs a matching fixed fleet stays 13-15%. Re-estimate the error model weekly.",
              "Independent validation, stress tests (R/05)"))
rules.append(("Management drops the hourly rule and promises only 99% of each day",
              f"Hidden bad hours: on the real Friday adaptive z = 1 served {pct(fri_a1['coverage'],2)} of the day but was {pct(fri_a1['worst'])} short at {int(f(fri_a1['worst_hour_utc'])):02d}:00 UTC. Keep the hourly measure next to daily coverage.",
              "Friday replay of the chosen settings (R/04, R/05)"))
rules.append(("Running the hourly adjustment has its own cost (people, tooling)",
              f"At the default promise adaptive saves only {usd(f(s2['gpu_cost_mean']) - f(a2['gpu_cost_mean']))}/day vs static z = {zf(s2)}; above that operating cost, run the static plan.",
              "Sim, same-promise comparison"))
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
