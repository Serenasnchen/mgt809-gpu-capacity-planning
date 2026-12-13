"""Cross-check of the MaxMin sheet with an exact MILP solver (HiGHS via scipy).

Reads data/plan_from_excel.csv and data/model_inputs.csv (both exported by solve_models.ps1),
solves (a) the max-min model and (b) the 'minimize total shortfall' alternative with the same
budget, and writes the alternative's results into _build/excel_extra_solver.json
(keys maxmin_alt, maxmin_alt_cov) so the workbook can show the comparison.
Excel Solver's own branch-and-bound gets stuck on (b) because many hours are interchangeable
(the problem is highly degenerate), so (b) is solved here and pasted as values. Because (b) has many optimal plans
with the same total shortfall, we report the one most favourable to it: among its optima, the best worst hour and then
the fewest hours below 93% (lexicographic stages), so the comparison with max-min is conservative.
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


TB_STARTS = 1e-4   # tie-break used in the Excel MaxMin objective (C11 = m - 0.0001 x total starts); 1e-3 would trade away m


def solve(kind, total_cap=None, m_floor=None):
    """Variables: y (T starts), x (T active), s (T served = min(D, x)), m (worst-hour coverage), b (T: hour below 93%).
    kind = "maxmin"   : max m - TB_STARTS * total starts                     (same objective as the Excel sheet)
           "alt"      : min total shortfall                                  (stage 1)
           "alt_m"    : max m  s.t. total shortfall <= total_cap             (stage 2: best worst hour among stage-1 optima)
           "alt_h93"  : min #hours below 93% s.t. stage-1 and stage-2 values (stage 3: fewest bad hours among those)"""
    n = 3 * T + 1 + T
    iy, ix, isv, im, ib = (lambda t: t), (lambda t: T + t), (lambda t: 2 * T + t), 3 * T, (lambda t: 3 * T + 1 + t)
    A, lb, ub = [], [], []
    def row(coefs, lo, hi):
        r = np.zeros(n)
        for k, v in coefs: r[k] += v
        A.append(r); lb.append(lo); ub.append(hi)
    for t in range(T):
        row([(ix(t), 1), (ix((t - 1) % T), -1), (iy((t - 1) % T), -1)], -np.inf, 0)   # x_t <= x_{t-1} + y_{t-1} (cyclic)
        row([(ix(t), 1), (iy(t), 1)], -np.inf, CAP)                                  # active + starting <= quota
        row([(isv(t), 1), (ix(t), -1)], -np.inf, 0)                                  # served <= x
        row([(ix(t), 1), (im, -D[t])], 0, np.inf)                                    # x_t >= m D_t
        row([(ix(t), 1), (ib(t), D[t])], 0.93 * D[t], np.inf)                        # x_t >= 0.93 D_t unless b_t = 1
    row([(ix(t), P) for t in range(T)] + [(iy(t), P * W) for t in range(T)], -np.inf, budget)   # budget
    if total_cap is not None: row([(isv(t), 1) for t in range(T)], D.sum() - total_cap, np.inf)  # total shortfall <= cap
    if m_floor is not None: row([(im, 1)], m_floor, np.inf)
    bl = np.zeros(n); bu = np.full(n, np.inf)
    bu[0:T] = MS; bu[im] = 1; bu[3 * T + 1:] = 1
    for t in range(T): bu[isv(t)] = D[t]
    cost = np.zeros(n); cost[T:2 * T] = P; cost[0:T] = P * W
    c = np.zeros(n)
    if kind == "maxmin":
        c[im] = -1; c[0:T] = TB_STARTS
    elif kind == "alt":
        c[2 * T:3 * T] = -1; c += 1e-9 * cost
    elif kind == "alt_m":
        c[im] = -1; c += 1e-9 * cost
    else:
        c[3 * T + 1:] = 1; c += 1e-9 * cost
    integ = np.zeros(n); integ[0:2 * T] = 1; integ[3 * T + 1:] = 1   # starts and active GPUs are whole numbers
    res = milp(c, constraints=LinearConstraint(np.array(A), lb, ub), bounds=Bounds(bl, bu), integrality=integ,
               options={"mip_rel_gap": 1e-9, "time_limit": 120})
    if res.x is None:
        raise SystemExit(f"{kind}: {res.message}")
    y, x = np.round(res.x[0:T]), np.round(res.x[T:2 * T])
    cov = np.minimum(1, x / D)
    return {"cost": float(P * np.sum(x + W * y)), "cov": float(np.sum(np.minimum(D, x)) / np.sum(D)),
            "worst": float(cov.min()), "h93": int(np.sum(cov < 0.93 - 1e-12)), "hourly": [float(v) for v in cov],
            "short": float(np.sum(np.maximum(D - x, 0))), "y": [float(v) for v in y], "x": [float(v) for v in x],
            "status": res.message}


mm = solve("maxmin")
a1 = solve("alt")
a2 = solve("alt_m", total_cap=a1["short"] + 1e-6)
alt = solve("alt_h93", total_cap=a1["short"] + 1e-6, m_floor=a2["worst"] - 1e-9)
a4 = solve("alt_h93", total_cap=a1["short"] + 1e-6)                      # fewest bad hours, any worst hour
print(f"MILP cost {milp_cost:,.2f}  budget {budget:,.2f}")
print(f"max-min (Excel objective): worst {mm['worst']:.4%} cov {mm['cov']:.4%} cost {mm['cost']:,.2f} starts integer: {all(float(v).is_integer() for v in mm['y'])}")
print(f"min total shortfall      : cov {a1['cov']:.4%}; best worst hour among its optima {a2['worst']:.4%}; fewest hours < 93% {alt['h93']} (first optimum found had {a1['h93']})")
print(f"fewest hours < 93% among ALL its optima: {a4['h93']} (worst hour then {a4['worst']:.4%})")
print(f"chosen alternative plan  : worst {alt['worst']:.4%} cov {alt['cov']:.4%} cost {alt['cost']:,.2f} h<93% {alt['h93']}")
path = os.path.join(ROOT, "_build", "excel_extra_solver.json")
ex = json.load(open(path, encoding="utf-8-sig")) if os.path.exists(path) else {}
ex["maxmin_alt_cov"] = alt["hourly"]
ex["maxmin_alt"] = {k: alt[k] for k in ("cost", "cov", "worst", "h93")}
ex["maxmin_highs_check"] = {"worst": mm["worst"], "cov": mm["cov"], "cost": mm["cost"], "y": mm["y"], "x": mm["x"]}
ex["maxmin_alt_note"] = {"best_worst_among_optima": a2["worst"], "h93_at_best_worst": alt["h93"],
                         "fewest_h93_among_optima": a4["h93"], "worst_at_fewest_h93": a4["worst"]}
json.dump(ex, open(path, "w", encoding="utf-8"), indent=1)
print("wrote", path)
