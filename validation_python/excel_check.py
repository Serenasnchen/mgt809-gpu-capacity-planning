"""Step B: independent re-solve of the Excel models without Excel.
 - Forecast sheet (LINEST Fourier K=4) and error model
 - Buffer_GRG (convex newsvendor; KKT => one common z for all hours)
 - Plan_MILP and every buffer-level plan: exact dynamic program (global optimum)
 - Excel Solver sweeps (Integer Optimality 0.1%): are they truly optimal?
 - MaxMin: max-min worst-hour coverage and min-total-shortfall under a 3% budget cut
"""
import math, json
import numpy as np, pandas as pd
from simport import REPO, OUT, p, plan, pbb, F24

res = {}
hc = pd.read_csv(f"{REPO}/data/hourly_conv.csv")
hc["gpu"] = (hc.input_tokens / p["PrefillTPS"] + hc.output_tokens / p["DecodeTPS"]) / 3600 / p["Util"]
tr = hc[hc.date.isin(["2024-05-13", "2024-05-14", "2024-05-15", "2024-05-16"])].copy()

# ---------------- Forecast + error model ----------------
def fourier(h, K=4):
    cols = [np.ones_like(h, dtype=float)]
    for k in range(1, K + 1):
        cols += [np.sin(2 * np.pi * k * h / 24), np.cos(2 * np.pi * k * h / 24)]
    return np.column_stack(cols)
beta, *_ = np.linalg.lstsq(fourier(tr.hour.to_numpy()), tr.gpu.to_numpy(), rcond=None)
fc = fourier(np.arange(24)) @ beta
fit = fourier(tr.hour.to_numpy()) @ beta
r2 = 1 - ((tr.gpu - fit) ** 2).sum() / ((tr.gpu - tr.gpu.mean()) ** 2).sum()
tr["err"] = (tr.gpu.to_numpy() - fc[tr.hour]) / fc[tr.hour]
dm = tr.groupby("date").err.mean()
sd_day = dm.std(ddof=1)
tr["within"] = tr.err - tr.date.map(dm)
sd_hour = np.array([tr.within[tr.hour.isin([(h + 23) % 24, h, (h + 1) % 24])].std(ddof=1) for h in range(24)])
res["forecast_max_abs_diff_GPUs"] = float(np.abs(fc - plan.forecast).max())
res["forecast_R2"] = float(r2)
res["sd_day"] = (float(sd_day), p["SdDay"])
res["sd_hour_max_abs_diff"] = float(np.abs(sd_hour - plan.sd_hour).max())
sd_total = np.sqrt(sd_day ** 2 + sd_hour ** 2)
res["sd_total_max_abs_diff"] = float(np.abs(sd_total - plan.sd_total).max())
res["peak_need_MonThu"] = float(tr.gpu.max())

# ---------------- Buffer_GRG ----------------
from math import erf, sqrt, exp, pi
Phi = lambda z: 0.5 * (1 + erf(z / sqrt(2)))
phi = lambda z: exp(-z * z / 2) / sqrt(2 * pi)
L = lambda z: phi(z) - z * (1 - Phi(z))          # standard normal loss function
sig = plan.forecast.to_numpy() * plan.sd_total.to_numpy()
allowed = (1 - p["CovTarget"]) * plan.forecast.sum()
lo, hi = 0.0, 3.0
for _ in range(200):
    mid = (lo + hi) / 2
    if sum(s * L(mid) for s in sig) > allowed: lo = mid
    else: hi = mid
zstar = hi
obj = sum(p["PriceGPU"] * f * (1 + zstar * sd) + p["PenaltyShort"] * f * sd * L(zstar)
          for f, sd in zip(plan.forecast, plan.sd_total))
solver_z = (plan.buffer / plan.sd_total).to_numpy()
res["GRG_zstar_exact"] = zstar
res["GRG_solver_z_range"] = (float(solver_z.min()), float(solver_z.max()))
res["GRG_objective_exact"] = obj
res["GRG_objective_excel"] = 3674.540287165572
res["GRG_newsvendor_z_no_target"] = 0.4307272992954576  # qnorm(2/3)
res["GRG_avg_buffer_exact"] = float((plan.forecast * (1 + zstar * plan.sd_total)).sum() / plan.forecast.sum() - 1)

# ---------------- Exact DP for the Plan_MILP family ----------------
def solve_plan(D, cov=0.99, hcap=0.05, maxs=6, cap=72, warm=0.5, price=3.0, budget=None, xlb=None, mode="mincost", cmax_usd=4600):
    """Exact optimum of: min price*sum(x + warm*y) s.t. x_t <= x_{t-1} + y_{t-1} (cyclic), y <= maxs,
    x + y <= cap, u_t >= D_t - x_t, 0 <= u_t <= hcap*D_t, sum u <= (1-cov)*sum D, x integer, y >= 0.
    Optimal y_t = max(0, x_{t+1} - x_t). Cost is tracked exactly on an integer grid (unit = price/4).
    x_t is limited to [lb_t, ub_t], ub_t = max_k(ceil(D_{t+k}) - maxs*k): any x_t above ub_t can be clipped
    without adding shortfall and without raising cost (each extra start costs < one saved GPU-hour).
    mode='mincost' -> min cost; mode='minshort' -> min total shortfall with cost <= budget."""
    unit = price * 0.25
    wx = int(round(price / unit)); wy = int(round(price * warm / unit))
    assert abs(wy * unit - price * warm) < 1e-9
    D = np.asarray(D, float); T = len(D)
    lbs = [max(0, math.ceil((1 - hcap) * d - 1e-9)) for d in D]
    if xlb is not None: lbs = [max(a, b) for a, b in zip(lbs, xlb)]
    cD = [math.ceil(d - 1e-12) for d in D]
    ubs = [min(cap, max(cD[(t + k) % T] - maxs * k for k in range(T))) for t in range(T)]
    if any(l > cap for l in lbs): return None
    ubs = [max(u, l) for u, l in zip(ubs, lbs)]
    C = int(cmax_usd / unit) + 1
    budget_sh = (1 - cov) * D.sum() + 1e-9
    best = None
    for x0 in range(lbs[0], ubs[0] + 1):
        cur = {x0: np.full(C, np.inf)}
        cur[x0][wx * x0] = max(0.0, D[0] - x0)
        for t in range(1, T):
            nxt = {}
            prev = sorted(cur)
            # suffix minimum over predecessors x_prev >= xn (no starts needed)
            suf = {}; run = np.full(C, np.inf)
            for xp in reversed(prev):
                run = np.minimum(run, cur[xp]); suf[xp] = run
            for xn in range(lbs[t], ubs[t] + 1):
                u = max(0.0, D[t] - xn); base = wx * xn
                cand = np.full(C, np.inf)
                ge = [xp for xp in prev if xp >= xn]
                if ge:
                    m = suf[ge[0]]
                    cand[base:] = np.minimum(cand[base:], m[:C - base])
                for xp in prev:
                    if xn - maxs <= xp < xn:
                        k = base + wy * (xn - xp)
                        if k < C: cand[k:] = np.minimum(cand[k:], cur[xp][:C - k])
                if np.isfinite(cand).any(): nxt[xn] = cand + u
            cur = nxt
        for x23, row in cur.items():
            if x0 - x23 > maxs: continue
            k = wy * max(0, x0 - x23)
            if mode == "mincost":
                ok = np.where(row <= budget_sh)[0]
                if len(ok):
                    c = (ok[0] + k) * unit
                    best = c if best is None else min(best, c)
            else:
                cc = (np.arange(C) + k) * unit
                ok = row[cc <= budget + 1e-9]
                if len(ok) and np.isfinite(ok).any():
                    s = ok.min()
                    best = s if best is None else min(best, s)
    return best

rows = []
D0 = plan.demand_plan.to_numpy()
rows.append(dict(model="Plan_MILP base (GRG buffer)", excel_or_highs=3601.5, exact=solve_plan(D0)))
xs, ys = plan.x.to_numpy(), plan.y.to_numpy()
u = np.maximum(0, D0 - xs)
feas = dict(starts_ok=bool((ys <= 6 + 1e-9).all()), quota_ok=bool((xs + ys <= 72 + 1e-9).all()),
            flow_ok=bool(all(xs[t] <= xs[t - 1] + ys[t - 1] + 1e-9 for t in range(24))),
            hourcap_ok=bool((u <= 0.05 * D0 + 1e-9).all()), coverage=float(1 - u.sum() / D0.sum()),
            worst_hour_short=float((u / D0).max()), cost=float(3 * (xs.sum() + 0.5 * ys.sum())),
            gpu_hours=float(xs.sum() + 0.5 * ys.sum()), starts=float(ys.sum()), peak=int(xs.max()))
res["base_plan_feasibility"] = feas
for z in sorted(pbb.z.unique()):
    pz = pbb[np.abs(pbb.z - z) < 1e-9].sort_values("hour")
    rows.append(dict(model=f"plans_by_buffer z={z:g}", excel_or_highs=float(pz.cost.iloc[0]), exact=solve_plan(pz.demand_plan.to_numpy())))

# Excel Solver sweeps (paste-as-values in Sensitivity sheet, many flagged code 14 = within 0.1% tolerance)
sw = pd.read_csv(f"{REPO}/output/excel_sweeps_plan.csv")
for _, r in sw.iterrows():
    kw = {}; D = D0
    if r.sweep == "Daily coverage target": kw["cov"] = float(r.setting)
    elif r.sweep == "Hourly shortfall cap": kw["hcap"] = float(r.setting)
    elif r.sweep == "Max GPU starts per hour": kw["maxs"] = int(float(r.setting))
    elif r.sweep == "Warm-up hours billed per start": kw["warm"] = float(r.setting)
    elif r.sweep == "GPU throughput (x baseline)": D = D0 / float(r.setting)   # buffer % unchanged (common z)
    else: continue
    ex = solve_plan(D, **kw)
    rows.append(dict(model=f"Sweep: {r.sweep} = {r.setting}", excel_or_highs=r.cost, exact=ex, solver_code=r.code))
mil = pd.DataFrame(rows)
def gap(r):
    try: return float(r.excel_or_highs) - float(r.exact)
    except: return np.nan if not (str(r.excel_or_highs) == "infeasible" and r.exact is None) else 0.0
mil["excel_minus_exact"] = mil.apply(gap, axis=1)
mil.to_csv(f"{OUT}/check_2_excel_milp_exact.csv", index=False)
print(mil.to_string())

# ---------------- MaxMin ----------------
budget = 3601.5 * 0.97
lo, hi = 0.80, 1.0
for _ in range(30):
    m = (lo + hi) / 2
    c = solve_plan(D0, cov=0.0, hcap=1.0, xlb=[math.ceil(m * d - 1e-12) for d in D0])
    if c is not None and c <= budget + 1e-9: lo = m
    else: hi = m
res["maxmin_m_exact_lower"] = lo
res["maxmin_budget"] = budget
minshort = solve_plan(D0, cov=0.0, hcap=1.0, budget=budget, mode="minshort")
res["min_total_shortfall_cov_exact"] = float(1 - minshort / D0.sum())
json.dump(res, open(f"{OUT}/check_2_excel_forecast_grg_maxmin.json", "w"), indent=1, default=float)
for k, v in res.items(): print(k, v)
