"""Cross-check of the MaxMin sheet with an exact MILP solver (HiGHS via scipy).

Reads data/plan_from_excel.csv and data/model_inputs.csv (both exported by solve_models.ps1),
solves (a) the max-min model and (b) the 'minimize total shortfall' alternative with the same
budget, and writes the alternative's results into _build/excel_extra_solver.json
(keys maxmin_alt, maxmin_alt_cov) so the workbook can show the comparison.
Excel Solver's own branch-and-bound gets stuck on (b) because many hours are interchangeable
(the problem is highly degenerate), so (b) is solved here and pasted as values.
"""
import csv, json, os, sys
import numpy as np
from scipy.optimize import milp, LinearConstraint, Bounds

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CUT = 0.03


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


plan = list(csv.DictReader(open(os.path.join(ROOT, "data", "plan_from_excel.csv"), encoding="utf-8-sig")))
inp = {r["name"]: num(r["value"]) for r in csv.DictReader(open(os.path.join(ROOT, "data", "model_inputs.csv"), encoding="utf-8-sig"))}
D = np.array([float(r["demand_plan"]) for r in plan])
x0 = np.array([float(r["x"]) for r in plan]); y0 = np.array([float(r["y"]) for r in plan])
P, W, MS, CAP = inp["PriceGPU"], inp["WarmUp"], inp["MaxStarts"], inp["ClusterCap"]
T = len(D)
milp_cost = P * float(np.sum(x0 + W * y0))
budget = milp_cost * (1 - CUT)


def solve(kind):
    # variables: y (T), x (T), then m (1) for maxmin or u (T) for alt
    nx = 2 * T + (1 if kind == "maxmin" else T)
    iy = lambda t: t
    ix = lambda t: T + t
    A, lb, ub = [], [], []
    for t in range(T):  # x_t <= x_{t-1} + y_{t-1}  (cyclic)
        r = np.zeros(nx); r[ix(t)] = 1; r[ix((t - 1) % T)] -= 1; r[iy((t - 1) % T)] -= 1
        A.append(r); lb.append(-np.inf); ub.append(0)
        r = np.zeros(nx); r[ix(t)] = 1; r[iy(t)] = 1  # x + y <= quota
        A.append(r); lb.append(-np.inf); ub.append(CAP)
    r = np.zeros(nx); r[T:2 * T] = P; r[0:T] = P * W  # budget
    A.append(r); lb.append(-np.inf); ub.append(budget)
    c = np.zeros(nx)
    bl = np.zeros(nx); bu = np.full(nx, np.inf); bu[0:T] = MS
    if kind == "maxmin":
        for t in range(T):  # x_t - m D_t >= 0
            r = np.zeros(nx); r[ix(t)] = 1; r[2 * T] = -D[t]
            A.append(r); lb.append(0); ub.append(np.inf)
        c[2 * T] = -1; bu[2 * T] = 1
    else:
        for t in range(T):  # u_t + x_t >= D_t
            r = np.zeros(nx); r[ix(t)] = 1; r[2 * T + t] = 1
            A.append(r); lb.append(D[t]); ub.append(np.inf)
        c[2 * T:] = 1
    integ = np.zeros(nx); integ[T:2 * T] = 1
    res = milp(c, constraints=LinearConstraint(np.array(A), lb, ub), bounds=Bounds(bl, bu), integrality=integ,
               options={"mip_rel_gap": 1e-6, "time_limit": 120})
    if res.x is None:
        raise SystemExit(f"{kind}: {res.message}")
    y, x = res.x[0:T], np.round(res.x[T:2 * T])
    cov = np.minimum(1, x / D)
    return {"cost": float(P * np.sum(x + W * y)), "cov": float(np.sum(np.minimum(D, x)) / np.sum(D)),
            "worst": float(cov.min()), "h93": int(np.sum(cov < 0.93)), "hourly": [float(v) for v in cov],
            "status": res.message}


mm = solve("maxmin"); alt = solve("alt")
print(f"MILP cost {milp_cost:,.2f}  budget {budget:,.2f}")
print(f"max-min : worst {mm['worst']:.4%} cov {mm['cov']:.4%} cost {mm['cost']:,.2f}  ({mm['status']})")
print(f"min-sum : worst {alt['worst']:.4%} cov {alt['cov']:.4%} cost {alt['cost']:,.2f} h<93% {alt['h93']}  ({alt['status']})")
path = os.path.join(ROOT, "_build", "excel_extra_solver.json")
ex = json.load(open(path, encoding="utf-8-sig")) if os.path.exists(path) else {}
ex["maxmin_alt_cov"] = alt["hourly"]
ex["maxmin_alt"] = {k: alt[k] for k in ("cost", "cov", "worst", "h93")}
ex["maxmin_highs_check"] = {"worst": mm["worst"], "cov": mm["cov"], "cost": mm["cost"]}
json.dump(ex, open(path, "w", encoding="utf-8"), indent=1)
print("wrote", path)
