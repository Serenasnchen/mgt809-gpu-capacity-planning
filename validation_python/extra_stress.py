import os
import numpy as np, pandas as pd
from simport import *
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'validate.py')).read(); ns = {}; exec(src.split("def wilson")[0], ns); mpv = ns['make_paths_v']
rows = []
for name, kw in [("day_sd_x1.5", dict(day_scale=1.5)), ("laplace", dict(err="laplace")), ("shift+5%", dict(shift=0.05))]:
    D = mpv(10000, 2026, **kw)
    for g in ["Adaptive plan", "Static plan"]:
        for z in sorted(pbb.z.unique()):
            if z < 1.5: continue
            s = summ(metrics(D, run_setting(D, g, z)))
            rows.append(dict(scenario=name, group=g, z=z, cost=s["gpu_cost_mean"], both=s["p_meet_both"], p99=s["p_meet_99"]))
    for N in range(60, 73):
        s = summ(metrics(D, run_setting(D, "Fixed fleet", N)))
        rows.append(dict(scenario=name, group="Fixed fleet", z=N, cost=s["gpu_cost_mean"], both=s["p_meet_both"], p99=s["p_meet_99"]))
r = pd.DataFrame(rows); r.to_csv(f"{OUT}/validation_stress_buffer_needed.csv", index=False)
for (sc, g), d in r.groupby(["scenario", "group"], sort=False):
    ok = d[d.both >= 0.9]
    print(sc, g, "cheapest passing:", None if ok.empty else ok.iloc[0][["z", "cost", "both"]].to_dict())
