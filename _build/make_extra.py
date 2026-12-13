# Collects results from the Excel solve (reports, sweeps) and the R simulation into
# _build/excel_extra.json, which build_workbook.py uses for the text tables.
import csv, json, os, re
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
B = os.path.join(ROOT, "_build")

def parse_report(path):
    rows = [l.rstrip("\n").split("\t") for l in open(path, encoding="utf-8")]
    out, section = [], None
    for r in rows:
        joined = " ".join(r)
        if "Variable Cells" in joined: section = "var"; continue
        if re.search(r"\bConstraints\b", joined) and not re.search(r"\$[A-Z]+\$\d+", joined): section = "con"; continue
        cells = [c for c in r if c.strip() != ""]
        addr = next((c for c in cells if re.fullmatch(r"\$[A-Z]+\$\d+", c.strip())), None)
        if not addr or not section: continue
        i = cells.index(addr)
        rest = cells[i + 1:]
        nums = []
        name = ""
        for c in rest:
            try: nums.append(float(c))
            except ValueError:
                if not nums: name = (name + " " + c).strip()
        out.append(dict(section=section, cell=addr, name=name, nums=nums))
    return out

extra = {}
sj = os.path.join(B, "excel_extra_solver.json")
if os.path.exists(sj):
    extra.update(json.load(open(sj, encoding="utf-8-sig")))

lp = parse_report(os.path.join(B, "lp_report.tsv")) if os.path.exists(os.path.join(B, "lp_report.tsv")) else []
def hour_of(cell):  # rows 12..35 = hours 0..23
    return int(re.findall(r"\d+", cell)[0]) - 12

shadow = []
con = {r["cell"]: r for r in lp if r["section"] == "con"}
var = [r for r in lp if r["section"] == "var"]
def sp(r): return r["nums"][1] if len(r["nums"]) > 1 else None
if "$F$36" in con:
    s = sp(con["$F$36"])
    shadow.append(dict(label="Daily coverage constraint (F36 <= F38)", value=s,
                       meaning=f"Allowing one more GPU-hour of shortfall in the day saves ${abs(s):.2f}. Raising coverage by 0.1 point (about 1.2 GPU-hours) costs about ${abs(s)*1.2:.2f} per day."))
def best(prefix, sign=1):
    c = [(r, sp(r)) for k, r in con.items() if k.startswith(prefix) and sp(r) is not None]
    c = [x for x in c if abs(x[1]) > 1e-6]
    return sorted(c, key=lambda x: -abs(x[1]))
for r, s in best("$H$")[:2]:
    shadow.append(dict(label=f"Hourly cap, hour {hour_of(r['cell'])}:00", value=s,
                       meaning=f"Letting hour {hour_of(r['cell'])}:00 run 1 GPU-hour shorter would save ${abs(s):.2f}: this is the hour where the 5% hourly rule binds hardest."))
for r, s in best("$I$")[:1]:
    shadow.append(dict(label=f"Cluster quota, hour {hour_of(r['cell'])}:00", value=s,
                       meaning=f"One more GPU of quota in hour {hour_of(r['cell'])}:00 would save ${abs(s):.2f} per day."))
for r, s in best("$D$")[:2]:
    shadow.append(dict(label=f"GPUs available at {hour_of(r['cell'])}:00 (ramp)", value=s,
                       meaning=f"One extra GPU already running when hour {hour_of(r['cell'])}:00 starts would save ${abs(s):.2f}: ramps are expensive because GPUs must be started (and paid) an hour early."))
starts = [(r, r["nums"][1]) for r in var if r["cell"].startswith("$C$") and len(r["nums"]) > 1 and abs(r["nums"][1]) > 1e-6]
starts = sorted(starts, key=lambda x: -abs(x[1]))
for r, s in starts[:2]:
    shadow.append(dict(label=f"Start limit, hour {hour_of(r['cell'])}:00 (reduced cost)", value=s,
                       meaning=f"Being allowed one more GPU start at {hour_of(r['cell'])}:00 is worth ${abs(s):.2f} per day: this is where the 6-starts-per-hour limit binds."))
extra["shadow"] = shadow
extra["lp_raw"] = lp

cpm = parse_report(os.path.join(B, "cpm_report.tsv")) if os.path.exists(os.path.join(B, "cpm_report.tsv")) else []
cc = {r["cell"]: r for r in cpm if r["section"] == "con"}
extra["cpm"] = {"shadow": sp(cc["$C$27"]) if "$C$27" in cc else None}
vf = os.path.join(ROOT, "output", "value_of_fast_start.csv")
if os.path.exists(vf):
    for r in csv.DictReader(open(vf)):
        if r["policy"] == "Adaptive plan":
            extra["cpm"]["value"] = float(r["value_per_day"])
        if r["policy"] == "Reactive":
            extra["cpm"]["value_reactive"] = float(r["value_per_day"])

# text pieces (recommendation + decision rules) are added by write_text.py
tj = os.path.join(B, "text.json")
if os.path.exists(tj):
    extra.update(json.load(open(tj, encoding="utf-8")))
json.dump(extra, open(os.path.join(B, "excel_extra.json"), "w", encoding="utf-8"), indent=1)
print(json.dumps({k: v for k, v in extra.items() if k not in ("lp_raw", "maxmin_alt_cov")}, indent=1)[:3000])
