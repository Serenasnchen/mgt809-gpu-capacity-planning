# merges _build/sweep_<group>.csv files into output/excel_sweeps_plan.csv and output/excel_sweeps_sourcing.csv
import os, csv
B = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(B)
plan_groups = ["cov", "hourcap", "maxstarts", "throughput", "warmup", "buffer"]
src_groups = ["resprice", "apiprice"]
for groups, out, cols in [(plan_groups, "excel_sweeps_plan.csv", ["sweep", "setting", "cost", "worst", "cov", "peak", "starts", "code"]),
                          (src_groups, "excel_sweeps_sourcing.csv", ["sweep", "setting", "cost", "saving", "reserved", "signed", "api", "code"])]:
    rows = []
    for g in groups:
        f = os.path.join(B, f"sweep_{g}.csv")
        if os.path.exists(f):
            for line in open(f, encoding="utf-8-sig"):
                line = line.strip()
                if line:
                    parts = line.split(",")
                    row = dict(zip(cols, parts))
                    if row.get("code", "").strip() == "5":   # infeasible: Solver leaves the last trial values, so blank them
                        for k in cols[2:-1]:
                            row[k] = ""
                        row["cost"] = "infeasible"
                    rows.append(row)
    with open(os.path.join(ROOT, "output", out), "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols); w.writeheader(); w.writerows(rows)
    print(out, len(rows))
