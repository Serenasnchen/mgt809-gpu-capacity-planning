"""Plan_MILP re-solved for several safety-buffer levels with an exact MILP solver (HiGHS via scipy).

Same model as the Plan_MILP sheet: choose active GPUs x_t (integer) and starts y_t for 24 hours (cyclic),
x_t <= x_{t-1} + y_{t-1}; u_t >= D_t - x_t; 0 <= u_t <= HourCap * D_t; y_t <= MaxStarts; x_t + y_t <= ClusterCap;
sum u <= (1 - CovTarget) * sum D; minimize PriceGPU * sum(x + WarmUp * y).
Planning demand D_t = forecast_t * (1 + z * sd_total_t).

Why Python here: the Excel buffer sweep (sweeps.ps1 -Group buffer) gave the same cost at z = 0 ($3,469.50) and was
within Solver's 0.1% integer tolerance at z = 0.25 ($3,522.00 vs exact $3,520.50), but Excel's branch-and-bound ran
for more than 10 minutes at z = 0.5, so the frontier plans are produced here.
Writes data/plans_by_buffer.csv (read by R/03_simulation.R; z = 0 to 2.5 in steps of 0.125), data/plans_by_buffer_meta.csv
(the inputs used, so R can warn if they are out of date) and _build/sweep_buffer.csv (Sensitivity sheet, main z values).
Run it again after changing Inputs and refreshing data/ with R/00_export_from_excel.R.
"""
import csv, os
import numpy as np
from scipy.optimize import milp, LinearConstraint, Bounds

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ZS = [round(0.125 * k, 3) for k in range(21)]          # 0, 0.125, ..., 2.5 (fine grid for R)
ZS_SHOW = [0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0]    # rows shown in the Sensitivity sheet


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


plan = list(csv.DictReader(open(os.path.join(ROOT, "data", "plan_from_excel.csv"), encoding="utf-8-sig")))
inp = {r["name"]: num(r["value"]) for r in csv.DictReader(open(os.path.join(ROOT, "data", "model_inputs.csv"), encoding="utf-8-sig"))}
Fc = np.array([float(r["forecast"]) for r in plan]); sd = np.array([float(r["sd_total"]) for r in plan])
P, W, MS, CAP, COV, HC = (inp[k] for k in ("PriceGPU", "WarmUp", "MaxStarts", "ClusterCap", "CovTarget", "HourCap"))
T = 24


def solve_plan(D):
    n = 3 * T  # y, x, u
    iy = lambda t: t % T; ix = lambda t: T + (t % T); iu = lambda t: 2 * T + t
    c = np.zeros(n); c[:T] = P * W; c[T:2 * T] = P
    A, lb, ub = [], [], []
    for t in range(T):
        r = np.zeros(n); r[ix(t)] += 1; r[ix(t - 1)] -= 1; r[iy(t - 1)] -= 1; A.append(r); lb.append(-np.inf); ub.append(0)
        r = np.zeros(n); r[iu(t)] = 1; r[ix(t)] = 1; A.append(r); lb.append(D[t]); ub.append(np.inf)
        r = np.zeros(n); r[ix(t)] = 1; r[iy(t)] = 1; A.append(r); lb.append(-np.inf); ub.append(CAP)
    r = np.zeros(n); r[2 * T:] = 1; A.append(r); lb.append(-np.inf); ub.append((1 - COV) * D.sum())
    bl = np.zeros(n); bu = np.full(n, np.inf); bu[:T] = MS
    for t in range(T):
        bu[iu(t)] = HC * D[t]
    integ = np.zeros(n); integ[T:2 * T] = 1  # x integer; minimizing cost makes y_t = max(0, x_{t+1} - x_t), so y is whole too (checked below)
    res = milp(c, constraints=LinearConstraint(np.array(A), lb, ub), bounds=Bounds(bl, bu), integrality=integ,
               options={"mip_rel_gap": 1e-9, "time_limit": 300})
    if res.x is None:
        return None
    return res.fun, res.x[:T], np.round(res.x[T:2 * T])


pb = [["z", "hour", "buffer", "demand_plan", "x", "y", "cost", "code"]]
sw = []
for z in ZS:
    buf = z * sd; D = Fc * (1 + buf)
    out = solve_plan(D)
    show = any(abs(z - v) < 1e-9 for v in ZS_SHOW)
    zs = next((v for v in ZS_SHOW if abs(z - v) < 1e-9), z)   # same label as before in the Sensitivity sheet
    if out is None:
        if show: sw.append(["Safety buffer (z x forecast s.d.)", zs, "infeasible", "", "", "", "", "HiGHS"])
        continue
    cost, y, x = out
    assert np.allclose(y, np.round(y), atol=1e-6), f"fractional GPU starts at z = {z}"
    short = np.maximum(D - x, 0)
    if show: sw.append(["Safety buffer (z x forecast s.d.)", zs, round(cost, 4), (short / D).max(), 1 - short.sum() / D.sum(), x.max(), y.sum(), "HiGHS"])
    for h in range(T):
        pb.append([z, h, buf[h], D[h], x[h], round(y[h], 6), round(cost, 4), "HiGHS"])
    print(f"z {z:4.2f}  avg buffer {buf.mean():6.2%}  cost {cost:9.2f}  peak {x.max():.0f}  starts {y.sum():.0f}")

with open(os.path.join(ROOT, "data", "plans_by_buffer.csv"), "w", newline="", encoding="utf-8") as fh:
    csv.writer(fh).writerows(pb)
with open(os.path.join(ROOT, "_build", "sweep_buffer.csv"), "w", newline="", encoding="utf-8") as fh:
    csv.writer(fh).writerows(sw)
with open(os.path.join(ROOT, "data", "plans_by_buffer_meta.csv"), "w", newline="", encoding="utf-8") as fh:
    meta = [["name", "value"]] + [[k, inp[k]] for k in ("PriceGPU", "WarmUp", "MaxStarts", "ClusterCap", "CovTarget", "HourCap")]
    meta += [["forecast_sum", float(Fc.sum())], ["sd_sum", float(sd.sum())]]
    csv.writer(fh).writerows(meta)
print("wrote plans_by_buffer.csv, plans_by_buffer_meta.csv and sweep_buffer.csv")
