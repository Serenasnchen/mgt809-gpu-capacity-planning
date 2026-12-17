"""Step A: reproduce every number in the delivered R outputs (seed 809, 1,000 days)
and compare with the CSVs shipped in the repo."""
import numpy as np, pandas as pd
from simport import *

out = {}
Dm = make_paths()
pols = ["Fixed fleet", "Reactive", "Static plan", "Adaptive plan"]
res = {pl: metrics(Dm, run_policy(Dm, pl)) for pl in pols}
summary = pd.DataFrame([dict(policy=pl, **summ(res[pl])) for pl in pols])
summary["saving_vs_fixed"] = 1 - summary.gpu_cost_mean / summary.gpu_cost_mean[0]
out["sim_summary"] = summary

# frontier
fr = []
def add_fr(group, label, val, m):
    s = summ(m); fr.append(dict(group=group, label=label, buffer_pct=val, gpu_cost_mean=s["gpu_cost_mean"],
        coverage_mean=s["coverage_mean"], worst_p90=s["worst_p90"], p_meet_99=s["p_meet_99"], p_meet_both=s["p_meet_both"]))
for N in [56, 60, 63, 66, 70]:
    add_fr("Fixed fleet", f"Fixed fleet, N = {N}", N / p["FixedN"] - 1, metrics(Dm, run_policy(Dm, "Fixed fleet", N=N)))
for hh in [0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.40]:
    add_fr("Reactive", f"Reactive, headroom {round(100*hh)}%", hh, metrics(Dm, run_policy(Dm, "Reactive", h=hh)))
for z in [0, 0.25, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2]:
    X, Y, pz = plan_z(z); bpct = pz.demand_plan.sum() / F24.sum() - 1
    add_fr("Static plan", f"Static plan, z = {z:.2f}", bpct, metrics(Dm, run_policy(Dm, "Static plan", planX=X, planY=Y)))
    add_fr("Adaptive plan", f"Adaptive plan, z = {z:.2f}", bpct, metrics(Dm, run_policy(Dm, "Adaptive plan", planX=X, planY=Y)))
out["sim_frontier"] = pd.DataFrame(fr)

# promises (full candidate grids, exactly as in R)
cand = []
def add_c(group, label, knob, m):
    s = summ(m); cand.append(dict(group=group, label=label, knob=knob, **{k: s[k] for k in
        ["gpu_cost_mean", "coverage_mean", "p_meet_99", "worst_p90", "p_meet_both"]}))
for N in range(40, int(p["ClusterCap"]) + 1):
    add_c("Fixed fleet", f"N = {N}", N, metrics(Dm, run_policy(Dm, "Fixed fleet", N=N)))
for hh in np.round(np.arange(0, 0.6 + 1e-9, 0.01), 2):
    add_c("Reactive", f"headroom {round(100*hh)}%", hh, metrics(Dm, run_policy(Dm, "Reactive", h=hh)))
for z in sorted(pbb.z.unique()):
    for pl in ["Static plan", "Adaptive plan"]:
        add_c(pl, f"z = {z:g}", z, metrics(Dm, run_setting(Dm, pl, z)))
cand = pd.DataFrame(cand)
pass
promises = {"99% of the work on average": lambda d: d.coverage_mean >= p["CovTarget"] - 1e-12,
            "99% on at least 9 days in 10": lambda d: d.p_meet_99 >= 0.9,
            "99% AND no hour >5% short, 9 days in 10": lambda d: d.p_meet_both >= 0.9}
prom = []
for pr, f in promises.items():
    for g in ["Adaptive plan", "Static plan", "Fixed fleet", "Reactive"]:
        d = cand[cand.group == g]; ok = d[f(d)]
        b = ok.loc[ok.gpu_cost_mean.idxmin()]
        prom.append(dict(promise=pr, **b.to_dict()))
prom = pd.DataFrame(prom)
prom["saving_vs_matched_fixed"] = np.nan
for pr in promises:
    i = prom.promise == pr
    fx = prom.loc[i & (prom.group == "Fixed fleet"), "gpu_cost_mean"].iloc[0]
    prom.loc[i, "saving_vs_matched_fixed"] = 1 - prom.loc[i, "gpu_cost_mean"] / fx
out["sim_promises"] = prom

stress = []
for pr in list(promises)[1:]:
    for g in ["Adaptive plan", "Static plan"]:
        z = prom.loc[(prom.promise == pr) & (prom.group == g), "knob"].iloc[0]
        for sh in [0, -0.11, 0.05, 0.10]:
            D2 = Dm if sh == 0 else make_paths(shift=sh)
            s = summ(metrics(D2, run_setting(D2, g, z)))
            stress.append(dict(promise=pr, policy=g, z=z, shift=sh, gpu_cost_mean=s["gpu_cost_mean"],
                               coverage_mean=s["coverage_mean"], p_meet_99=s["p_meet_99"],
                               p_meet_both=s["p_meet_both"], worst_p90=s["worst_p90"]))
out["sim_promise_stress"] = pd.DataFrame(stress)

sens = []
def add_s(sweep, setting, pl, m):
    s = summ(m); sens.append(dict(sweep=sweep, setting=setting, policy=pl, **{k: s[k] for k in
        ["gpu_cost_mean", "penalized_cost_mean", "coverage_mean", "worst_p90", "p_meet_99", "delay_p90"]}))
for L in range(3):
    for pl in ["Reactive", "Adaptive plan"]:
        add_s("GPU start-up lead time", f"{L} " + ("hour (base)" if L == 1 else "hours"), pl, metrics(Dm, run_policy(Dm, pl, lead=L)))
for k in [0.5, 1, 1.5, 2]:
    D2 = make_paths(scale_err=k)
    for pl in pols: add_s("Forecast error (x baseline s.d.)", f"x{k:g}", pl, metrics(D2, run_policy(D2, pl)))
for sp in [0, 0.25, 0.5]:
    D2 = make_paths(surge_p=sp)
    for pl in pols: add_s("Chance of a 3-hour +30% surge", f"{100*sp:g}%", pl, metrics(D2, run_policy(D2, pl)))
for sh in [-0.11, 0.05, 0.10]:
    D2 = make_paths(shift=sh)
    for pl in pols: add_s("Whole day above/below forecast", f"{round(100*sh):+d}%", pl, metrics(D2, run_policy(D2, pl)))
out["sim_sensitivity"] = pd.DataFrame(sens)

Da, hc = real_friday_matrix()
chk = []
for pl in pols:
    m = metrics(Da, run_policy(Da, pl))
    chk.append(dict(policy=pl, gpu_cost=m.gpu_cost[0], coverage=m["cov"][0], worst=m.worst[0], delay=m.delay[0]))
out["backtest_check"] = pd.DataFrame(chk)

# ---- compare with shipped CSVs -------------------------------------------------
report = []
for name, df in out.items():
    ref = pd.read_csv(f"{REPO}/output/{name}.csv")
    num = [c for c in ref.columns if pd.api.types.is_numeric_dtype(ref[c]) and c in df.columns]
    a = df[num].to_numpy(float); b = ref[num].to_numpy(float)
    both_nan = np.isnan(a) & np.isnan(b)
    diff = np.where(both_nan, 0, np.abs(a - b))
    rel = diff / np.maximum(1, np.abs(b))
    report.append(dict(file=f"output/{name}.csv", rows=len(ref), values_compared=int(np.isfinite(b).sum()),
                       max_abs_diff=float(np.nanmax(diff)), max_rel_diff=float(np.nanmax(rel)),
                       identical_to_1e9=bool(np.nanmax(rel) < 1e-9)))
    pass
rep = pd.DataFrame(report)
rep.to_csv(f"{OUT}/check_1_R_reproduction.csv", index=False)
print(rep.to_string())
