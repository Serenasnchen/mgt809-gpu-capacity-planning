"""Step C: independent Monte Carlo validation (Ruiyan).
Policy settings are FIXED at the values chosen in the original 1,000-day run; only the
random demand scenarios are new. The RNG emulates R exactly, so R/05_independent_validation.R
reproduces every number here."""
import numpy as np, pandas as pd, math
from rrng import RRNG
from simport import *

def make_paths_v(S, seed, shift=0.0, day_scale=1.0, hour_scale=1.0, err="iid", rho=0.6):
    rng = RRNG(seed)
    shock = rng.rnorm(S * 3, 0, sdd * day_scale).reshape(3, S).T
    if err == "laplace":
        u = rng.unif(S * 54)
        z = (-np.sign(u - 0.5) * np.log(1 - 2 * np.abs(u - 0.5)) / np.sqrt(2)).reshape(54, S).T
    else:
        z = rng.rnorm(S * 54, 0, 1).reshape(54, S).T
    if err == "ar1":
        e = np.empty_like(z); e[:, 0] = z[:, 0]
        for j in range(1, 54):
            e[:, j] = rho * e[:, j - 1] + np.sqrt(1 - rho ** 2) * z[:, j]
        z = e
    noise = z * (sdh[hr] * hour_scale)[None, :]
    Dm = Fv[None, :] * (1 + shock[:, day - 1] + noise)
    if shift != 0:
        Dm[:, C0] *= (1 + shift)
    return np.maximum(Dm, 0)

def wilson(k, n, zc=1.959963984540054):
    ph = k / n; den = 1 + zc * zc / n
    c = (ph + zc * zc / (2 * n)) / den; h = zc * math.sqrt(ph * (1 - ph) / n + zc * zc / (4 * n * n)) / den
    return c - h, c + h

prom = pd.read_csv(f"{REPO}/output/sim_promises.csv")
front = pd.read_csv(f"{REPO}/output/sim_frontier.csv")
short = {"99% of the work on average": "Mean 99%", "99% on at least 9 days in 10": "Daily 99% on 9/10 days",
         "99% AND no hour >5% short, 9 days in 10": "Joint (99% + hour<=5%) on 9/10 days"}
SET = []
for _, r in prom.iterrows():
    SET.append(dict(promise=short[r.promise], group=r.group, label=r.label, knob=r.knob,
                    orig_cost=r.gpu_cost_mean, orig_cov=r.coverage_mean, orig_p99=r.p_meet_99,
                    orig_both=r.p_meet_both, orig_worst_p90=r.worst_p90))
fa2 = front[front.label == "Adaptive plan, z = 2.00"].iloc[0]
SET.append(dict(promise="Joint (99% + hour<=5%) on 9/10 days", group="Adaptive plan", label="z = 2 (extra check)", knob=2.0,
                orig_cost=fa2.gpu_cost_mean, orig_cov=fa2.coverage_mean, orig_p99=fa2.p_meet_99, orig_both=fa2.p_meet_both,
                orig_worst_p90=fa2.worst_p90))
summ0 = pd.read_csv(f"{REPO}/output/sim_summary.csv")
for g, lab, grp in [("Base Adaptive (GRG buffer)", "GRG buffer (avg 3.9%)", "Adaptive plan"),
                    ("Base Static (GRG buffer)", "GRG buffer (avg 3.9%)", "Static plan"),
                    ("Fixed fleet", "N = 66 (peak)", "Fixed fleet"), ("Reactive", "Evo-tuned h = 5%", "Reactive")]:
    r = summ0[summ0.policy == grp].iloc[0]
    knob = 66 if g == "Fixed fleet" else (p["ReactH"] if g == "Reactive" else np.nan)
    SET.append(dict(promise="Base policies (README table)", group=g, label=lab, knob=knob, orig_cost=r.gpu_cost_mean,
                    orig_cov=r.coverage_mean, orig_p99=r.p_meet_99, orig_both=r.p_meet_both, orig_worst_p90=r.worst_p90))
SET = pd.DataFrame(SET)

def evaluate(Dm):
    out = []
    for _, s in SET.iterrows():
        m = metrics(Dm, run_setting(Dm, s.group, s.knob))
        sm = summ(m); n = len(m)
        k99 = int(round(sm["p_meet_99"] * n)); kb = int(round(sm["p_meet_both"] * n))
        out.append(dict(gpu_cost_mean=sm["gpu_cost_mean"], coverage_mean=sm["coverage_mean"],
                        p_meet_99=sm["p_meet_99"], p99_lo=wilson(k99, n)[0], p99_hi=wilson(k99, n)[1],
                        p_meet_both=sm["p_meet_both"], both_lo=wilson(kb, n)[0], both_hi=wilson(kb, n)[1],
                        worst_mean=sm["worst_mean"], worst_p90=sm["worst_p90"], delay_p90=sm["delay_p90"], n=n))
    return pd.DataFrame(out)

S = 10000
# ---- 1. primary independent run: new seed 2026, 10,000 days -------------------------
D1 = make_paths_v(S, 2026)
prim = pd.concat([SET.reset_index(drop=True), evaluate(D1)], axis=1)

# ---- 2. ten more independent seeds (2027-2036), 100,000 days in total ---------------
reps = []
for sd in range(2027, 2037):
    e = evaluate(make_paths_v(S, sd)); e["seed"] = sd; e["row"] = range(len(e)); reps.append(e)
reps = pd.concat(reps)
pool = reps.groupby("row").agg(rep_cost=("gpu_cost_mean", "mean"), rep_cov=("coverage_mean", "mean"),
                               rep_p99=("p_meet_99", "mean"), rep_p99_min=("p_meet_99", "min"), rep_p99_max=("p_meet_99", "max"),
                               rep_both=("p_meet_both", "mean"), rep_both_min=("p_meet_both", "min"),
                               rep_both_max=("p_meet_both", "max"))
prim = pd.concat([prim, pool.reset_index(drop=True)], axis=1)

def target_col(promise):
    return {"Mean 99%": ("coverage_mean", 0.99), "Daily 99% on 9/10 days": ("p_meet_99", 0.90),
            "Joint (99% + hour<=5%) on 9/10 days": ("p_meet_both", 0.90)}.get(promise, (None, None))
verdict = []
for _, r in prim.iterrows():
    col, thr = target_col(r.promise)
    if col is None: verdict.append(""); continue
    orig = {"coverage_mean": r.orig_cov, "p_meet_99": r.orig_p99, "p_meet_both": r.orig_both}[col]
    new = r[col]; rep = {"coverage_mean": r.rep_cov, "p_meet_99": r.rep_p99, "p_meet_both": r.rep_both}[col]
    lo = {"coverage_mean": np.nan, "p_meet_99": r.p99_lo, "p_meet_both": r.both_lo}[col]
    hi = {"coverage_mean": np.nan, "p_meet_99": r.p99_hi, "p_meet_both": r.both_hi}[col]
    if new >= thr and rep >= thr and (np.isnan(lo) or lo >= thr): v = "PASS (robust)"
    elif new >= thr and rep >= thr: v = "PASS (marginal: CI touches target)"
    elif new < thr and rep < thr and (np.isnan(hi) or hi < thr): v = "FAIL"
    else: v = "BORDERLINE"
    verdict.append(v)
prim["verdict"] = verdict
# Wilson CI of the ORIGINAL 1,000-day estimate
prim["orig_both_ci"] = [f"{wilson(round(b*1000),1000)[0]:.3f}-{wilson(round(b*1000),1000)[1]:.3f}" for b in prim.orig_both]
prim["orig_p99_ci"] = [f"{wilson(round(b*1000),1000)[0]:.3f}-{wilson(round(b*1000),1000)[1]:.3f}" for b in prim.orig_p99]
prim.to_csv(f"{OUT}/validation_independent.csv", index=False)
reps.to_csv(f"{OUT}/validation_replications.csv", index=False)

# ---- 3. stress / model-risk tests on the seed-2026 scenarios -------------------------
stress_cfg = [("Same error model (seed 2026)", {}),
              ("Whole day +5% above forecast", dict(shift=0.05)),
              ("Whole day -11% (Friday-like)", dict(shift=-0.11)),
              ("Day-level error s.d. x1.5", dict(day_scale=1.5)),
              ("Hour errors autocorrelated (rho = 0.6)", dict(err="ar1")),
              ("Hour errors heavy-tailed (Laplace)", dict(err="laplace"))]
key = SET.index[(SET.promise != "Base policies (README table)")]
st = []
for name, kw in stress_cfg:
    Dx = make_paths_v(S, 2026, **kw)
    for i in key:
        s = SET.loc[i]
        sm = summ(metrics(Dx, run_setting(Dx, s.group, s.knob)))
        st.append(dict(scenario=name, promise=s.promise, group=s.group, label=s.label, **{k: sm[k] for k in
                  ["gpu_cost_mean", "coverage_mean", "p_meet_99", "p_meet_both", "worst_p90"]}))
st = pd.DataFrame(st); st.to_csv(f"{OUT}/validation_stress.csv", index=False)

# ---- 4. re-select cheapest qualifying setting on seed 2026, confirm on seeds 2027-2036 ---
def grid_eval(Dm):
    c = []
    for N in range(40, 73):
        c.append(("Fixed fleet", N, summ(metrics(Dm, run_setting(Dm, "Fixed fleet", N)))))
    for hh in np.round(np.arange(0, 0.6 + 1e-9, 0.01), 2):
        c.append(("Reactive", hh, summ(metrics(Dm, run_setting(Dm, "Reactive", hh)))))
    for z in sorted(pbb.z.unique()):
        for g in ["Static plan", "Adaptive plan"]:
            c.append((g, z, summ(metrics(Dm, run_setting(Dm, g, z)))))
    return pd.DataFrame([dict(group=g, knob=k, **s) for g, k, s in c])
gA = grid_eval(D1)
pass
DB = np.vstack([make_paths_v(S, sd) for sd in range(2027, 2037)])
gB = grid_eval(DB)
pass
rules = {"Mean 99%": lambda d: d.coverage_mean >= 0.99 - 1e-12, "Daily 99% on 9/10 days": lambda d: d.p_meet_99 >= 0.9,
         "Joint (99% + hour<=5%) on 9/10 days": lambda d: d.p_meet_both >= 0.9}
resel = []
for pr, f in rules.items():
    for g in ["Adaptive plan", "Static plan", "Fixed fleet", "Reactive"]:
        dA = gA[gA.group == g]; okA = dA[f(dA)]; bA = okA.loc[okA.gpu_cost_mean.idxmin()]
        bB = gB[(gB.group == g) & (np.abs(gB.knob - bA.knob) < 1e-9)].iloc[0]
        o = prom[(prom.promise.map(short) == pr) & (prom.group == g)].iloc[0]
        resel.append(dict(promise=pr, group=g, original_knob=o.knob, original_cost=o.gpu_cost_mean,
                          reselected_knob=bA.knob, reselected_cost_A=bA.gpu_cost_mean,
                          metric_A={"Mean 99%": bA.coverage_mean, "Daily 99% on 9/10 days": bA.p_meet_99}.get(pr, bA.p_meet_both),
                          confirm_cost_B=bB.gpu_cost_mean,
                          metric_B={"Mean 99%": bB.coverage_mean, "Daily 99% on 9/10 days": bB.p_meet_99}.get(pr, bB.p_meet_both)))
resel = pd.DataFrame(resel)
for pr in rules:
    i = resel.promise == pr
    fx = resel.loc[i & (resel.group == "Fixed fleet"), "confirm_cost_B"].iloc[0]
    resel.loc[i, "saving_vs_matched_fixed_B"] = 1 - resel.loc[i, "confirm_cost_B"] / fx
resel.to_csv(f"{OUT}/validation_reselection.csv", index=False)

# ---- 5. real Friday replay of every fixed setting (no retuning) -----------------------
Da, _ = real_friday_matrix()
fri = []
for _, s in SET.iterrows():
    r = run_setting(Da, s.group, s.knob); m = metrics(Da, r)
    miss = np.maximum(0, 1 - r["x"][0, C0] / Da[0, C0])
    fri.append(dict(promise=s.promise, group=s.group, label=s.label, gpu_cost=m.gpu_cost[0], coverage=m["cov"][0],
                    worst=m.worst[0], worst_hour_utc=int(np.argmax(miss)) if miss.max() > 0 else -1,
                    hours_over5=int(m.h5[0]), daily_ok=bool(m["cov"][0] >= 0.99 - 1e-12),
                    both_ok=bool(m["cov"][0] >= 0.99 - 1e-12 and m.worst[0] <= 0.05 + 1e-12)))
pd.DataFrame(fri).to_csv(f"{OUT}/validation_friday_all_settings.csv", index=False)

pd.set_option("display.width", 250); pd.set_option("display.max_columns", 40)
print(prim[["promise", "group", "label", "orig_cost", "gpu_cost_mean", "orig_p99", "p_meet_99", "rep_p99",
            "orig_both", "p_meet_both", "both_lo", "both_hi", "rep_both", "rep_both_min", "rep_both_max", "verdict"]].round(4).to_string())
print(resel.round(4).to_string())
print(pd.DataFrame(fri).round(4).to_string())
