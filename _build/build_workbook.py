# Builds MGT809_GPU_Capacity_Model.xlsx (formulas, layout, charts).
# Solver models are attached and solved afterwards by solve_models.ps1 (Excel COM).
# Pass 2 (after solving + R simulation) re-runs this script, which then also loads
# solved decision values (_build/solutions.json) and R outputs (output/*.csv).
import csv, json, os, sys, math
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter as CL
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.chart import LineChart, BarChart, ScatterChart, Reference, Series
from openpyxl.chart.layout import Layout, ManualLayout
from openpyxl.worksheet.properties import PageSetupProperties

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, sys.argv[1] if len(sys.argv) > 1 else "MGT809_GPU_Capacity_Model.xlsx")
SOL = os.path.join(ROOT, "_build", "solutions.json")
solutions = json.load(open(SOL)) if os.path.exists(SOL) else {}

def rcsv(path):
    p = os.path.join(ROOT, path)
    return list(csv.DictReader(open(p, encoding="utf-8"))) if os.path.exists(p) else None

hourly = rcsv("data/hourly_conv.csv")
tenmin = rcsv("data/tenmin_conv.csv")
fcmp = rcsv("output/forecast_model_comparison.csv")
sim_summary = rcsv("output/sim_summary.csv")
sim_frontier = rcsv("output/sim_frontier.csv")
_gord = {"Fixed fleet": 0, "Reactive": 1, "Static plan": 2, "Adaptive plan": 3}
sim_frontier = sorted(sim_frontier, key=lambda r_: _gord.get(r_["group"], 9))  # each group contiguous (chart ranges)
sim_sens = rcsv("output/sim_sensitivity.csv")
sim_hist = rcsv("output/sim_cost_hist.csv")
sim_check = rcsv("output/backtest_check.csv")
sim_prom = rcsv("output/sim_promises.csv")
# Independent validation (R/05_independent_validation.R, Ruiyan Ma)
v_ind = rcsv("output/validation_independent.csv")
v_str = rcsv("output/validation_stress.csv")
v_need = rcsv("output/validation_stress_buffer_needed.csv")
v_res = rcsv("output/validation_reselection.csv")
v_fri = rcsv("output/validation_friday_all_settings.csv")
SHORT = {"99% of the work on average": "Mean 99%", "99% on at least 9 days in 10": "Daily 99% on 9/10 days",
         "99% AND no hour >5% short, 9 days in 10": "Joint (99% + hour<=5%) on 9/10 days"}
LONG = {v: k for k, v in SHORT.items()}
def wilson_py(ph, n, zq=1.96):
    den = 1 + zq**2 / n; ctr = (ph + zq**2 / (2 * n)) / den
    hw = zq * (ph * (1 - ph) / n + zq**2 / (4 * n**2)) ** 0.5 / den
    return ctr - hw, ctr + hw
PROM_ROW, STRESS_CELL = {}, {}
xl_sweeps = rcsv("output/excel_sweeps.csv")
xl_extra = json.load(open(os.path.join(ROOT, "_build", "excel_extra.json"))) if os.path.exists(os.path.join(ROOT, "_build", "excel_extra.json")) else {}

# ------------------------------------------------------------------ styles
NAVY, BLUE, LBLUE = "1F3864", "2F5597", "DDEBF7"
F_TITLE = Font(name="Calibri", size=16, bold=True, color="FFFFFF")
F_SUB = Font(name="Calibri", size=11, italic=True, color="595959")
F_H = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
F_B = Font(name="Calibri", size=11, bold=True)
F_IN = Font(name="Calibri", size=11, color="0000FF")
F_NOTE = Font(name="Calibri", size=10, italic=True, color="595959")
F_SEC = Font(name="Calibri", size=12, bold=True, color=NAVY)
FILL_T = PatternFill("solid", fgColor=NAVY)
FILL_H = PatternFill("solid", fgColor=BLUE)
FILL_IN = PatternFill("solid", fgColor="FFF2CC")
FILL_DEC = PatternFill("solid", fgColor="C6EFCE")
FILL_CON = PatternFill("solid", fgColor="FCE4D6")
FILL_OBJ = PatternFill("solid", fgColor="FFD966")
FILL_KEY = PatternFill("solid", fgColor=LBLUE)
FILL_BAD = PatternFill("solid", fgColor="F8CBAD")
FILL_GREY = PatternFill("solid", fgColor="F2F2F2")
thin = Side(style="thin", color="BFBFBF")
BOX = Border(left=thin, right=thin, top=thin, bottom=thin)
WRAP = Alignment(wrap_text=True, vertical="top")
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)

FMT = {"int": "#,##0", "1": "#,##0.0", "2": "#,##0.00", "3": "0.000", "pct": "0.0%", "pct2": "0.00%",
       "usd": "$#,##0", "usd2": "$#,##0.00", "k": "#,##0,,\"M\"", "big": "#,##0"}

wb = Workbook()
wb.remove(wb.active)

def sheet(name, title, subtitle, widths=None, tab=None):
    ws = wb.create_sheet(name)
    ws.sheet_view.showGridLines = False
    ws["A1"] = title; ws["A1"].font = F_TITLE
    for c in range(1, 16):
        ws.cell(row=1, column=c).fill = FILL_T
    ws.row_dimensions[1].height = 26
    ws["A2"] = subtitle; ws["A2"].font = F_SUB
    if widths:
        for col, w in widths.items():
            ws.column_dimensions[col].width = w
    if tab: ws.sheet_properties.tabColor = tab
    ws.freeze_panes = None
    return ws

def put(ws, ref, value, style=None, fmt=None, bold=False, note=False, align=None):
    c = ws[ref]
    c.value = value
    if style == "in": c.font = F_IN; c.fill = FILL_IN; c.border = BOX
    elif style == "dec": c.fill = FILL_DEC; c.border = BOX; c.font = F_B
    elif style == "con": c.fill = FILL_CON; c.border = BOX
    elif style == "obj": c.fill = FILL_OBJ; c.border = BOX; c.font = F_B
    elif style == "key": c.fill = FILL_KEY; c.border = BOX; c.font = F_B
    elif style == "bad": c.fill = FILL_BAD; c.border = BOX
    elif style == "box": c.border = BOX
    elif style == "h": c.font = F_H; c.fill = FILL_H; c.alignment = CENTER; c.border = BOX
    elif style == "sec": c.font = F_SEC
    if bold: c.font = F_B
    if note: c.font = F_NOTE
    if fmt: c.number_format = FMT.get(fmt, fmt)
    if align: c.alignment = align
    return c

def header(ws, row, col0, labels, height=30):
    for i, lab in enumerate(labels):
        put(ws, f"{CL(col0+i)}{row}", lab, "h")
    ws.row_dimensions[row].height = height

def note(ws, ref, text, width_cols=None):
    c = put(ws, ref, text, note=True)
    c.alignment = Alignment(wrap_text=False, vertical="top")
    return c

def sol(sheetname, ref, default):
    return solutions.get(sheetname, {}).get(ref, default)

def name(nm, ref):
    wb.defined_names[nm] = DefinedName(nm, attr_text=ref)

HOURS = list(range(24))
def drow(d, h):  # Data sheet row for day index d (0=Sun May 12) and hour h
    return 5 + 24 * d + h

# ======================================================================== README
ws = sheet("README", "GPU Capacity Planning for LLM Inference - MGT809 Final Project",
           "Sining Chen | Yale SOM | Excel Solver + R | Data: Azure LLM Inference Trace 2024 (conversation service, May 12-18, 2024)",
           {"A": 3, "B": 30, "C": 62, "D": 46, "E": 30}, tab=NAVY)
r = 4
put(ws, f"B{r}", "Business decision", "sec"); r += 1
for line in [
    "How many GPUs should an LLM service run in each hour of tomorrow, and when should it start new GPUs,",
    "to keep cost low while still serving almost all requests - both over the whole day and in every single hour?",
    "Current practice: (1) keep a fixed fleet sized for the historical peak, or (2) reactive autoscaling that adds GPUs after load rises.",
    "What is different here: a new GPU needs ~1 hour to start and load the model, only 6 can start per hour, and demand jumps ~30% at 00:00 UTC.",
]:
    put(ws, f"B{r}", line); r += 1
r += 1
put(ws, f"B{r}", "How to use this workbook", "sec"); r += 1
steps = [
    ("1. Inputs", "All assumptions (blue cells on yellow). Change them here; every sheet updates."),
    ("2. Solver models", "Each green-shaded range is a Solver decision. Open Data > Solver on that sheet: the model is already saved there. Click Solve."),
    ("3. Order", "Forecast -> Buffer_GRG (solve) -> Plan_MILP (solve) -> LP_Shadow / MaxMin / Sourcing (solve) -> Backtest_Fri updates automatically."),
    ("4. Simulation", "R/03_simulation.R reads data/plan_from_excel.csv and runs 1,000 demand scenarios. R/05_independent_validation.R (Ruiyan Ma) freezes the chosen settings and re-tests them on 10,000 + 100,000 new scenarios and under stress; R/04_friday_decision.R (Guo Yu) replays the real Friday for them. Results are pasted in Sim_Results and Sensitivity (Part B)."),
    ("5. Live vs pasted", "LIVE formulas (update when you change Inputs and re-solve): Forecast, Buffer_GRG, Plan_MILP, LP_Shadow, MaxMin, Sourcing, Reactive_Evo, Backtest_Fri, Startup_CPM and the 'Real Friday' table on Dashboard. PASTED snapshot from R: Sim_Results, Sensitivity Parts A-B, and the simulation tables on Dashboard."),
    ("6. Refresh the simulation", "After changing Inputs: re-solve Buffer_GRG and Plan_MILP, save, then in R run R/00_export_from_excel.R (reads sheet Export_for_R), R/02_forecast.R and R/03_simulation.R. If you changed capacity inputs (throughput, prices, warm-up, start limit, quota, targets), run python _build/plans_by_buffer_highs.py before R/03 so the frontier plans match (R/03 warns otherwise). New results appear in output/*.csv."),
    ("7. Solver add-in", "File > Options > Add-ins > Manage Excel Add-ins > Go > tick Solver Add-in. Integer models are saved with Integer Optimality = 0.1% (about 20 seconds each)."),
]
for a, b in steps:
    put(ws, f"B{r}", a, bold=True); put(ws, f"C{r}", b); ws.merge_cells(f"C{r}:E{r}"); r += 1
r += 1
put(ws, f"B{r}", "Sheet map: which course method answers which question", "sec"); r += 1
header(ws, r, 2, ["Sheet", "Question it answers", "Course method", "Solver engine / tool"]); r += 1
smap = [
    ("Dashboard", "What should we do, and how much does it save?", "Decision summary (Tier 3)", "-"),
    ("Inputs", "What are we assuming?", "Model inputs", "-"),
    ("Data", "How much GPU work arrives each hour?", "Data cleaning (R), unit conversion", "R: 01_clean_aggregate.R"),
    ("Forecast", "What will tomorrow's hourly workload be? How wrong can we be?", "Linear regression / trendline (pricing case)", "LINEST + R: 02_forecast.R"),
    ("Buffer_GRG", "How much safety buffer should each hour get?", "Nonlinear optimization + multi-start check (portfolio case), newsvendor logic", "GRG Nonlinear (3 starting points)"),
    ("Plan_MILP", "How many GPUs to run / start each hour? (core model)", "Integer programming (airline dispatch, seat upgrade)", "Simplex LP + integer"),
    ("LP_Shadow", "What is +1 GPU of quota, +1 start/hour, or +0.1% coverage worth?", "Shadow prices / Sensitivity Report; LP relaxation and branch & bound gap", "Simplex LP (relaxed)"),
    ("MaxMin", "With a fixed budget, how do we protect the worst hour?", "Max-min objective (student-project assignment)", "Simplex LP + integer"),
    ("Sourcing", "Reserved contract vs on-demand GPUs vs outsourcing overflow to an API?", "Binary (either-or) variables; make-vs-buy (HW1 mask case)", "Simplex LP + binary/integer"),
    ("Reactive_Evo", "What is the best possible reactive autoscaling rule (fair baseline)?", "Genetic algorithm (New Haven delivery TSP)", "Evolutionary"),
    ("Backtest_Fri", "How would each policy have done on the real Friday, May 17?", "Historical replay; backlog recursion (MoWay case)", "Formulas"),
    ("Sim_Results", "How do policies compare over 1,000 uncertain days? Do the choices hold on new days?", "Monte Carlo simulation (SOM Airlines overbooking, MoWay); independent validation", "R: 03_simulation.R, 05_independent_validation.R"),
    ("Sensitivity", "When would our advice change?", "Sensitivity analysis: re-solving Solver + simulation sweeps", "Solver re-solves + R"),
    ("Startup_CPM", "Is it worth paying to make GPUs start faster?", "Critical path + crashing LP (Olan Builders)", "Simplex LP"),
]
for row in smap:
    for i, v in enumerate(row):
        c = put(ws, f"{CL(2+i)}{r}", v, "box"); c.alignment = WRAP
    r += 1
r += 1
put(ws, f"B{r}", "Colour legend", "sec"); r += 1
for st, txt in [("in", "Input assumption (change me)"), ("dec", "Solver decision variable (Solver changes these)"),
                ("con", "Constraint check cell"), ("obj", "Solver objective cell"), ("key", "Key result")]:
    put(ws, f"B{r}", "", st); put(ws, f"C{r}", txt); r += 1
r += 1
put(ws, f"B{r}", "Data and honesty notes", "sec"); r += 1
for line in [
    "Data: Microsoft Azure LLM Inference Trace 2024 (CC-BY 4.0), conversation service, 27.3 million requests, May 12-18, 2024 (UTC).",
    "Citation: Stojkovic et al., 'DynamoLLM: Designing LLM Inference Clusters for Performance and Energy Efficiency', HPCA 2025.",
    "The trace has no GPU counts, latency, or prices. GPU throughput, prices and start-up limits are planning assumptions (sheet Inputs),",
    "and every one of them is varied in the Sensitivity sheet. Results describe a modeled cluster, not Azure's real operations.",
    "Shortfall = workload that could not be served within its hour. It waits in a backlog (service measure) and is priced at an ASSUMED penalty of $9 per GPU-hour (risk weight, not a payment).",
    "Validation is limited: one held-out day (Friday) plus 1,000 simulated days built from 4 weekdays of errors. Holidays, seasonality and week-to-week change are not covered.",
    "Annual figures (x365) assume every day looks like this test week, with the same demand pattern and prices.",
]:
    put(ws, f"B{r}", line); r += 1

# ======================================================================== INPUTS
ws = sheet("Inputs", "Inputs - all assumptions in one place",
           "Blue numbers are assumptions you can change. Named cells (e.g. PriceGPU) are used by every other sheet. One 'GPU' = one NVIDIA H200 (141 GB) serving one full copy of a 70B-parameter model in FP8.",
           {"A": 3, "B": 24, "C": 34, "D": 12, "E": 18, "F": 90}, tab="FFC000")
header(ws, 4, 2, ["Section", "Parameter", "Value", "Unit", "Source / rationale"])
params = [
    ("Workload", "PrefillTPS", "Prompt (input) tokens per second, per GPU", 3500, "tokens/s", "int",
     "Hardware: one H200 (141 GB) holds a 70B model in FP8 (~70 GB of weights) with ~60 GB left for the KV cache (~100 concurrent requests of the trace's ~1,700-token average), so one GPU = one model copy and capacity grows one GPU at a time. (A 70B model in BF16 needs ~140 GB and would not fit on one 80 GB H100.) Prefill: ~140 GFLOP per token; 3,500 tokens/s uses ~490 TFLOPS, about 25% of the H200's ~2,000 TFLOPS dense FP8 peak - conservative."),
    ("Workload", "DecodeTPS", "Generated (output) tokens per second, per GPU", 400, "tokens/s", "int",
     "Decoding is memory-bandwidth bound: each step reads ~70 GB of FP8 weights at 4.8 TB/s (~15 ms), so a batch of ~8 requests gives ~500 tokens/s; 400 leaves room for KV-cache reads and a per-user speed target. Varied +/-20% in Sensitivity."),
    ("Workload", "Util", "Target utilization", 0.80, "share", "pct",
     "Plan GPUs to be at most 80% busy. Data sheet: 10-minute bursts average 6.6% above the hourly mean (90th pct 10%)."),
    ("Workload", "Scale", "Scale factor on the sampled trace", 1.0, "x", "2",
     "The public trace is a sample of production traffic; we treat it as the workload of one cluster."),
    ("Cost", "PriceGPU", "On-demand GPU price", 3.00, "$/GPU-hour", "usd2",
     "Assumed 2026 on-demand price for one H200 (specialist GPU clouds list H100/H200-class GPUs at roughly $2-4+ per GPU-hour; hyperscalers charge more). Every $ result scales with this price; % savings stay the same if the other prices move with it."),
    ("Cost", "WarmUp", "Billed start-up time per new GPU", 0.5, "GPU-hours", "2",
     "A new GPU is paid while it is allocated, boots and loads ~70 GB of FP8 model weights (~30 min, see Startup_CPM) before it can serve."),
    ("Cost", "PriceAPI", "Price of sending work to a partner LLM API", 9.00, "$/GPU-hour of work", "usd2",
     "Sourcing sheet only: a real purchase option (3x our own GPU cost)."),
    ("Cost", "PenaltyShort", "Shortfall penalty (assumed risk weight)", 9.00, "$/GPU-hour of unserved work", "usd2",
     "NOT a payment: the value we put on work not served within its hour (users wait). Set equal to the API price (3x GPU cost). Used by Buffer_GRG (newsvendor underage cost), Backtest_Fri and the R simulation ('GPU cost + shortfall penalty'). The same unserved work is also tracked as a backlog that waits for spare GPUs - a separate service measure, not a second cost."),
    ("Cost", "APIShare", "Max share of an hour the API partner accepts", 0.10, "share", "pct", "Sourcing sheet only."),
    ("Cost", "PriceRes", "Reserved (committed) GPU price", 2.00, "$/GPU-hour", "usd2",
     "~33% discount for committing to pay all 24 hours. Sourcing sheet only."),
    ("Cost", "ResMin", "Minimum reserved GPUs if a contract is signed", 20, "GPUs", "int", "Sourcing sheet only (either-or logic with a binary variable)."),
    ("Operations", "MaxStarts", "Max GPUs that can be started in one hour", 6, "GPUs/hour", "int",
     "Provisioning quota and model-loading bandwidth. This is what makes ramps hard. Varied in Sensitivity."),
    ("Operations", "ClusterCap", "Cluster quota (active + starting GPUs)", 72, "GPUs", "int", "Historical peak need is 66 GPUs."),
    ("Operations", "LeadTime", "Start-up lead time (FIXED model setting - not an input)", 1, "hours", "int",
     "Fixed by the model structure: in every Excel model a GPU started during hour t serves from hour t+1, so typing another value here changes nothing. The R simulation tests 0, 1 and 2 hours separately (Sensitivity, Part B)."),
    ("Service", "CovTarget", "Daily coverage target", 0.99, "share of workload", "pct", "From our proposal: serve at least 99% of the day's workload."),
    ("Service", "HourCap", "Max shortfall in any single hour", 0.05, "share of that hour", "pct",
     "Professor's feedback: keep an hourly measure so the missing 1% cannot pile up in one busy hour."),
    ("Policies", "AdaptWin", "Adaptive plan: look-back window", 6, "hours", "int", "Adaptive plan rescales the Solver plan by (actual / forecast) over the last 6 hours."),
    ("Policies", "AdaptD", "Adaptive plan: scale-down tolerance", 0.05, "share", "pct", "Shut GPUs down only if we hold >5% more than the rescaled plan."),
    ("Policies", "AdaptLo", "Adaptive plan: min rescale factor", 0.70, "x", "2", ""),
    ("Policies", "AdaptHi", "Adaptive plan: max rescale factor", 1.30, "x", "2", ""),
]
r = 5
PROW = {}
for sec, nm, lab, val, unit, fmt, src in params:
    put(ws, f"B{r}", sec, "box"); put(ws, f"C{r}", lab, "box")
    put(ws, f"D{r}", val, "box" if nm == "LeadTime" else "in", fmt); put(ws, f"E{r}", unit, "box")
    c = put(ws, f"F{r}", src, "box"); c.alignment = WRAP
    name(nm, f"Inputs!$D${r}"); PROW[nm] = r
    r += 1
r += 1
put(ws, f"B{r}", "Derived values (formulas - do not type over)", "sec"); r += 1
derived = [
    ("FixedN", "Fixed fleet size = historical peak need (Mon-Thu)", "=ROUNDUP(MAX(Data!$K$29:$K$124),0)", "GPUs", "int",
     "Current practice A: keep enough GPUs for the busiest hour seen in the training week, all day."),
    ("ReactH", "Reactive rule: headroom h (from Reactive_Evo)", "=Reactive_Evo!$C$11", "share", "pct", "Current practice B, tuned by the Evolutionary solver."),
    ("ReactG", "Reactive rule: trend weight g", "=Reactive_Evo!$C$12", "x", "3", ""),
    ("ReactD", "Reactive rule: scale-down tolerance d", "=Reactive_Evo!$C$13", "share", "pct", ""),
    ("SdDay", "Forecast error: day-level s.d.", "=Forecast!$P$50", "share", "pct2", "A whole day running above/below forecast (busy day)."),
    ("SdHourAvg", "Forecast error: average hour-level s.d.", "=AVERAGE(Forecast!$P$48:$AM$48)", "share", "pct2", "Hour-to-hour noise inside a day."),
]
for nm, lab, f, unit, fmt, src in derived:
    put(ws, f"B{r}", "Derived", "box"); put(ws, f"C{r}", lab, "box")
    put(ws, f"D{r}", f, "key", fmt); put(ws, f"E{r}", unit, "box")
    c = put(ws, f"F{r}", src, "box"); c.alignment = WRAP
    name(nm, f"Inputs!$D${r}"); PROW[nm] = r
    r += 1
ws.freeze_panes = "A5"

# ======================================================================== DATA
ws = sheet("Data", "Data - hourly workload from the Azure LLM Inference Trace 2024 (conversation)",
           "27,303,999 requests aggregated to 168 hours by R/01_clean_aggregate.R. GPU need = (input tokens / prefill speed + output tokens / decode speed) / 3600 / utilization.",
           {"A": 12, "B": 11, "C": 7, "D": 11, "E": 15, "F": 14, "G": 10, "H": 10, "I": 11, "J": 11, "K": 11, "L": 16, "M": 3, "N": 22, "O": 12, "P": 12, "Q": 12}, tab="70AD47")
header(ws, 4, 1, ["Date (UTC)", "Weekday", "Hour", "Requests", "Input tokens", "Output tokens", "Input tok / request",
                  "Output tok / request", "Prefill GPUs", "Decode GPUs", "GPU need", "Role"], height=45)
for i, row in enumerate(hourly):
    rr = 5 + i
    d = i // 24
    put(ws, f"A{rr}", row["date"]); put(ws, f"B{rr}", row["weekday"]); put(ws, f"C{rr}", int(row["hour"]))
    put(ws, f"D{rr}", int(float(row["requests"])), fmt="int"); put(ws, f"E{rr}", int(float(row["input_tokens"])), fmt="int")
    put(ws, f"F{rr}", int(float(row["output_tokens"])), fmt="int")
    put(ws, f"G{rr}", f"=E{rr}/D{rr}", fmt="int"); put(ws, f"H{rr}", f"=F{rr}/D{rr}", fmt="int")
    put(ws, f"I{rr}", f"=Scale*E{rr}/PrefillTPS/3600/Util", fmt="1")
    put(ws, f"J{rr}", f"=Scale*F{rr}/DecodeTPS/3600/Util", fmt="1")
    put(ws, f"K{rr}", f"=I{rr}+J{rr}", fmt="1")
    role = "Train" if 1 <= d <= 4 else ("Test (Friday)" if d == 5 else "Not used (weekend)")
    put(ws, f"L{rr}", role)
    if d == 5:
        for col in "ABCDEFGHIJKL": ws[f"{col}{rr}"].fill = FILL_KEY
ws.freeze_panes = "A5"
# daily summary
put(ws, "N4", "Daily summary", "h"); put(ws, "O4", "Requests", "h"); put(ws, "P4", "Avg GPU need", "h"); put(ws, "Q4", "Peak GPU need", "h")
days = ["Sun 12 May", "Mon 13 May", "Tue 14 May", "Wed 15 May", "Thu 16 May", "Fri 17 May", "Sat 18 May"]
for d in range(7):
    rr = 5 + d
    a, b = drow(d, 0), drow(d, 23)
    put(ws, f"N{rr}", days[d], "box"); put(ws, f"O{rr}", f"=SUM(D{a}:D{b})", "box", "int")
    put(ws, f"P{rr}", f"=AVERAGE(K{a}:K{b})", "box", "1"); put(ws, f"Q{rr}", f"=MAX(K{a}:K{b})", "box", "1")
# 10-minute burst factor (static from tenmin data)
import statistics
tw = []
for row in tenmin:
    tw.append((float(row["input_tokens"]) / 600 / 3500 + float(row["output_tokens"]) / 600 / 400) / 0.8)
pf = []
for i in range(168):
    blk = tw[6 * i:6 * i + 6]
    pf.append(max(blk) / (sum(blk) / 6))
pf_sorted = sorted(pf)
put(ws, "N14", "Within-hour bursts (10-minute data)", "sec")
put(ws, "N15", "Busiest 10 min / hourly mean: average", "box"); put(ws, "Q15", round(sum(pf) / len(pf), 3), "box", "3")
put(ws, "N16", "Busiest 10 min / hourly mean: 90th pct", "box"); put(ws, "Q16", round(pf_sorted[int(0.9 * 168)], 3), "box", "3")
put(ws, "N17", "Busiest 10 min / hourly mean: maximum", "box"); put(ws, "Q17", round(max(pf), 3), "box", "3")
note(ws, "N18", "Planning at 80% utilization leaves 25% room above the hourly average, which covers typical 10-minute bursts.")
ch = LineChart(); ch.title = "GPU need by hour, Sun May 12 - Sat May 18 (UTC)"; ch.height = 8; ch.width = 22
ch.y_axis.title = "GPUs needed"; ch.x_axis.title = "Hour of week"
ch.add_data(Reference(ws, min_col=11, min_row=4, max_row=172), titles_from_data=True)
ch.legend = None
ws.add_chart(ch, "N21")

# ======================================================================== FORECAST
ws = sheet("Forecast", "Forecast - regression of hourly GPU need on the daily cycle (trained on Mon-Thu)",
           "Model: GPU need = b0 + sum over k=1..4 of [a_k sin(2*pi*k*hour/24) + c_k cos(2*pi*k*hour/24)]. Coefficients come from LINEST and update automatically.",
           {"A": 11, "B": 6, "C": 9, **{CL(i): 8 for i in range(4, 12)}, "L": 9, "M": 10, "N": 3, "O": 10}, tab="70AD47")
put(ws, "B4", "Coefficient", bold=True)
labels = ["Intercept", "sin1", "cos1", "sin2", "cos2", "sin3", "cos3", "sin4", "cos4"]
for j, lab in enumerate(labels):
    put(ws, f"{CL(3+j)}4", lab, "h")
LIN = "LINEST($C$8:$C$103,$D$8:$K$103,TRUE,TRUE)"
put(ws, "C5", f"=INDEX({LIN},1,9)", "key", "2")
for j in range(1, 9):
    put(ws, f"{CL(3+j)}5", f"=INDEX({LIN},1,{9-j})", "key", "2")
put(ws, "L4", "R-squared", "h"); put(ws, "L5", f"=INDEX({LIN},3,1)", "key", "3")
put(ws, "M4", "Std error (GPUs)", "h"); put(ws, "M5", f"=INDEX({LIN},3,2)", "key", "2")
header(ws, 7, 1, ["Date", "Hour", "GPU need", "sin1", "cos1", "sin2", "cos2", "sin3", "cos3", "sin4", "cos4", "Fitted", "Error %"], height=30)
for i in range(96):
    rr = 8 + i; dr = 29 + i
    put(ws, f"A{rr}", f"=Data!A{dr}"); put(ws, f"B{rr}", f"=Data!C{dr}"); put(ws, f"C{rr}", f"=Data!K{dr}", fmt="1")
    for k in range(1, 5):
        put(ws, f"{CL(4+2*(k-1))}{rr}", f"=SIN(2*PI()*{k}*$B{rr}/24)", fmt="3")
        put(ws, f"{CL(5+2*(k-1))}{rr}", f"=COS(2*PI()*{k}*$B{rr}/24)", fmt="3")
    put(ws, f"L{rr}", f"=$C$5+SUMPRODUCT($D$5:$K$5,D{rr}:K{rr})", fmt="1")
    put(ws, f"M{rr}", f"=(C{rr}-L{rr})/L{rr}", fmt="pct")
ws.freeze_panes = "A8"
# forecast block
for col, w in {"P": 7, "Q": 7, "R": 7, "S": 7, "T": 7, "U": 7, "V": 7, "W": 7, "X": 10, "Y": 10, "Z": 10, "AA": 10, "AB": 9, "AC": 10, "AD": 8, "AE": 8, "AF": 8, "AG": 8}.items():
    ws.column_dimensions[col].width = w
put(ws, "O6", "Weekday forecast (same profile for every weekday) and test on Friday, May 17", "sec")
header(ws, 7, 15, ["Hour", "sin1", "cos1", "sin2", "cos2", "sin3", "cos3", "sin4", "cos4", "Forecast (GPUs)", "Hour error s.d.", "Total error s.d.",
                   "Friday actual", "Friday error %", "Thursday actual", "Mon", "Tue", "Wed", "Thu"], height=45)
for h in HOURS:
    rr = 8 + h
    put(ws, f"O{rr}", h)
    for k in range(1, 5):
        put(ws, f"{CL(16+2*(k-1))}{rr}", f"=SIN(2*PI()*{k}*$O{rr}/24)", fmt="3")
        put(ws, f"{CL(17+2*(k-1))}{rr}", f"=COS(2*PI()*{k}*$O{rr}/24)", fmt="3")
    put(ws, f"X{rr}", f"=$C$5+SUMPRODUCT($D$5:$K$5,P{rr}:W{rr})", "key", "1")
    put(ws, f"Y{rr}", f"=INDEX($P$48:$AM$48,1,O{rr}+1)", fmt="pct")
    put(ws, f"Z{rr}", f"=SQRT($P$50^2+Y{rr}^2)", fmt="pct")
    put(ws, f"AA{rr}", f"=Data!K{drow(5, h)}", fmt="1")
    put(ws, f"AB{rr}", f"=(AA{rr}-X{rr})/X{rr}", fmt="pct")
    put(ws, f"AC{rr}", f"=Data!K{drow(4, h)}", fmt="1")
    for j, d in enumerate([1, 2, 3, 4]):
        put(ws, f"{CL(30+j)}{rr}", f"=Data!K{drow(d, h)}", fmt="1")
put(ws, "W33", "Friday MAPE", bold=True); put(ws, "X33", "=SUMPRODUCT(ABS(AA8:AA31-X8:X31)/AA8:AA31)/24", "key", "pct")
put(ws, "W34", "Friday bias", bold=True); put(ws, "X34", "=SUM(AA8:AA31)/SUM(X8:X31)-1", "key", "pct")
note(ws, "Z33", "Friday ran ~11% below a normal weekday. No model trained on Mon-Thu can see this 'Friday effect' -")
note(ws, "Z34", "this is exactly the kind of forecast miss the buffer, the adaptive plan and the simulation must handle.")
# error model block
put(ws, "O36", "Forecast-error model (training residuals, % of forecast)", "sec")
put(ws, "O37", "Day \\ hour", "h")
for h in HOURS:
    put(ws, f"{CL(16+h)}37", h, "h")
put(ws, "AN37", "Day mean", "h")
for k, dn in enumerate(["Mon", "Tue", "Wed", "Thu"]):
    rr = 38 + k
    put(ws, f"O{rr}", dn, bold=True)
    for h in HOURS:
        put(ws, f"{CL(16+h)}{rr}", f"=INDEX($M$8:$M$103,{k*24+h+1})", fmt="pct")
    put(ws, f"AN{rr}", f"=AVERAGE(P{rr}:AM{rr})", "key", "pct")
put(ws, "O42", "Within-day", "h")
for k, dn in enumerate(["Mon", "Tue", "Wed", "Thu"]):
    rr = 43 + k
    put(ws, f"O{rr}", dn, bold=True)
    for h in HOURS:
        put(ws, f"{CL(16+h)}{rr}", f"={CL(16+h)}{38+k}-$AN{38+k}", fmt="pct")
put(ws, "O48", "Hour s.d.", bold=True)
for h in HOURS:
    c0, c1, c2 = CL(16 + (h - 1) % 24), CL(16 + h), CL(16 + (h + 1) % 24)
    if h == 0: f = f"=STDEV($AM$43:$AM$46,P43:Q46)"
    elif h == 23: f = f"=STDEV(AL43:AM46,$P$43:$P$46)"
    else: f = f"=STDEV({c0}43:{c2}46)"
    put(ws, f"{c1}48", f, "key", "pct")
note(ws, "P49", "Hour s.d. pools hours h-1, h, h+1 (12 values) to reduce noise.")
put(ws, "O50", "Day s.d.", bold=True); put(ws, "P50", "=STDEV(AN38:AN41)", "key", "pct2")
note(ws, "Q50", "s.d. of the four daily means: how much a whole day can run above/below forecast. Hour-level errors are added on top in the simulation.")
# model comparison (from R)
put(ws, "A106", "Model comparison (R/02_forecast.R): chosen model = Fourier K=4", "sec")
header(ws, 107, 1, ["Model", "", "", "Params", "Train R2", "Train MAPE", "CV MAPE (leave-one-day-out)", "Friday MAPE", "Friday bias"], height=45)
if fcmp:
    for i, row in enumerate(fcmp):
        rr = 108 + i
        put(ws, f"A{rr}", row["model"], "box"); ws.merge_cells(f"A{rr}:C{rr}")
        put(ws, f"D{rr}", int(float(row["parameters"])), "box")
        for col, key in zip("EFGHI", ["train_R2", "train_MAPE", "CV_MAPE", "Friday_MAPE", "Friday_bias"]):
            v = row[key]
            put(ws, f"{col}{rr}", None if v in ("NA", "") else (float(v) if key == "train_R2" else float(v) / 100), "box", "3" if key == "train_R2" else "pct")
note(ws, "A114", "Fourier K=4 matches hour-of-day averages on cross-validation (5.9% vs 5.8%) with 9 instead of 24 parameters, and beats the naive forecast (6.6%).")
note(ws, "A115", "On Friday all models over-forecast by 8-11%: Friday traffic is lower and four training days cannot reveal that.")
ch = LineChart(); ch.title = "Weekday forecast vs actual GPU need"; ch.height = 9; ch.width = 20
ch.y_axis.title = "GPUs"; ch.x_axis.title = "Hour (UTC)"
for col in [30, 31, 32, 33, 24, 27]:
    ch.add_data(Reference(ws, min_col=col, min_row=7, max_row=31), titles_from_data=True)
ch.set_categories(Reference(ws, min_col=15, min_row=8, max_row=31))
for i, s in enumerate(ch.series):
    if i < 4:
        s.graphicalProperties.line.solidFill = "BFBFBF"; s.graphicalProperties.line.width = 12000
    elif i == 4:
        s.graphicalProperties.line.solidFill = "1F3864"; s.graphicalProperties.line.width = 32000
    else:
        s.graphicalProperties.line.solidFill = "C00000"; s.graphicalProperties.line.width = 22000; s.graphicalProperties.line.dashStyle = "dash"
ws.add_chart(ch, "O53")

# ======================================================================== BUFFER_GRG
ws = sheet("Buffer_GRG", "Buffer_GRG - how much safety buffer per hour? (GRG Nonlinear + MultiStart)",
           "Capacity K = forecast x (1 + buffer). Expected unserved work for normal errors = sigma x [phi(z) - z(1 - Phi(z))]. Minimize GPU cost + expected shortfall penalty (PenaltyShort, an assumed risk weight), subject to expected daily coverage >= target.",
           {"A": 8, "B": 11, "C": 11, "D": 10, "E": 11, "F": 9, "G": 11, "H": 12, "I": 11, "J": 12, "K": 11, "L": 12, "M": 3, "N": 34, "O": 12}, tab="5B9BD5")
put(ws, "B4", "GPU price $/h", bold=True); put(ws, "C4", "=PriceGPU", "box", "usd2")
put(ws, "B5", "Shortfall penalty $/h", bold=True); put(ws, "C5", "=PenaltyShort", "box", "usd2")
put(ws, "B6", "Coverage target", bold=True); put(ws, "C6", "=CovTarget", "box", "pct")
header(ws, 8, 1, ["Hour", "Forecast F", "Error s.d. %", "Sigma (GPUs)", "Buffer %", "z = buffer / sigma", "Capacity K", "Exp. unserved", "GPU cost", "Exp. shortfall penalty", "Total exp. cost", "Exp. coverage (hour)"], height=45)
for h in HOURS:
    rr = 9 + h
    put(ws, f"A{rr}", h)
    put(ws, f"B{rr}", f"=Forecast!X{8+h}", fmt="1"); put(ws, f"C{rr}", f"=Forecast!Z{8+h}", fmt="pct")
    put(ws, f"D{rr}", f"=B{rr}*C{rr}", fmt="2")
    put(ws, f"E{rr}", sol("Buffer_GRG", f"E{rr}", 0), "dec", "pct2")
    put(ws, f"F{rr}", f"=E{rr}*B{rr}/D{rr}", fmt="3")
    put(ws, f"G{rr}", f"=B{rr}*(1+E{rr})", "key", "2")
    put(ws, f"H{rr}", f"=D{rr}*(NORMDIST(F{rr},0,1,FALSE)-F{rr}*(1-NORMSDIST(F{rr})))", fmt="3")
    put(ws, f"I{rr}", f"=$C$4*G{rr}", fmt="usd2"); put(ws, f"J{rr}", f"=$C$5*H{rr}", fmt="usd2")
    put(ws, f"K{rr}", f"=I{rr}+J{rr}", fmt="usd2"); put(ws, f"L{rr}", f"=1-H{rr}/B{rr}", fmt="pct2")
put(ws, "A33", "Total", bold=True)
for col, fmt in [("B", "1"), ("G", "1"), ("H", "2"), ("I", "usd"), ("J", "usd")]:
    put(ws, f"{col}33", f"=SUM({col}9:{col}32)", "box", fmt)
put(ws, "K33", "=SUM(K9:K32)", "obj", "usd2")
put(ws, "N4", "Allowed expected unserved (GPU-h)", "box"); put(ws, "O4", "=(1-C6)*B33", "con", "2")
put(ws, "N5", "Expected daily coverage", "box"); put(ws, "O5", "=1-H33/B33", "key", "pct2")
put(ws, "N6", "Average buffer (capacity-weighted)", "box"); put(ws, "O6", "=G33/B33-1", "key", "pct2")
put(ws, "N7", "Newsvendor z* if no coverage target", "box"); put(ws, "O7", "=NORMSINV(1-C4/C5)", "box", "3")
put(ws, "N8", "Solver's z (hour 0)", "box"); put(ws, "O8", "=F9", "box", "3")
note(ws, "N10", "Solver: minimize K33 by changing E9:E32")
note(ws, "N11", "subject to H33 <= O4 and -10% <= E9:E32 <= 30%.")
note(ws, "N12", "Engine: GRG Nonlinear (smooth: NORMDIST, NORMSDIST).")
note(ws, "N14", "Check: with no coverage target the answer is the")
note(ws, "N15", "newsvendor ratio P(demand <= K) = 1 - c/p = 0.667,")
note(ws, "N16", "z* = 0.43. The 99% target pushes z higher, and the")
note(ws, "N17", "same z in every hour (equal marginal cost), so hours")
note(ws, "N18", "with noisier forecasts get a larger % buffer.")
put(ws, "N20", "Global check: solve from 3 starting points", "sec")
header(ws, 21, 14, ["Start (all hours)", "Objective $"], height=30)
put(ws, "P21", "Avg buffer", "h")
for i, st_ in enumerate(xl_extra.get("grg_starts", [])):
    put(ws, f"N{22+i}", st_["start"], "box", "pct"); put(ws, f"O{22+i}", st_["objective"], "box", "usd2"); put(ws, f"P{22+i}", st_["avg_buffer"], "box", "pct2")
note(ws, "N25", "Same answer from every start (the expected-shortfall curve is convex),")
note(ws, "N26", "so this local optimum is the global one - the idea behind MultiStart.")
ws.column_dimensions["P"].width = 11
ch = BarChart(); ch.type = "col"; ch.title = "Safety buffer by hour"; ch.height = 7; ch.width = 16
ch.add_data(Reference(ws, min_col=5, min_row=8, max_row=32), titles_from_data=True)
ch.set_categories(Reference(ws, min_col=1, min_row=9, max_row=32)); ch.legend = None
ch.y_axis.numFmt = "0%"; ch.y_axis.title = "Buffer"; ch.x_axis.title = "Hour (UTC)"
ws.add_chart(ch, "N28")

# ======================================================================== PLAN_MILP & LP_SHADOW
def plan_sheet(nm, title, sub, integer=True):
    ws = sheet(nm, title, sub, {"A": 7, "B": 11, "C": 9, "D": 9, "E": 11, "F": 10, "G": 11, "H": 10, "I": 10, "J": 9, "K": 9, "L": 10, "M": 10, "N": 10, "O": 9, "P": 3, "Q": 34, "R": 13}, tab="C00000" if integer else "ED7D31")
    for rr, lab, f, fmt in [(4, "GPU price $/GPU-h", "=PriceGPU", "usd2"), (5, "Warm-up GPU-h per start", "=WarmUp", "2"),
                            (6, "Max starts per hour", "=MaxStarts", "int"), (7, "Cluster quota (GPUs)", "=ClusterCap", "int"),
                            (8, "Max shortfall in one hour", "=HourCap", "pct"), (9, "Daily coverage target", "=CovTarget", "pct")]:
        put(ws, f"A{rr}", lab, bold=True); put(ws, f"C{rr}", f, "box", fmt)
    header(ws, 11, 1, ["Hour", "Planning demand D", "Starts y", "Active x", "Available (x+y last hour)", "Shortfall u", "D - x", "Hourly cap",
                       "Active + starting", "Max starts", "Quota", "GPU-hours paid", "Cost $", "Coverage in hour", "Idle GPUs"], height=45)
    for h in HOURS:
        rr = 12 + h
        put(ws, f"A{rr}", h)
        put(ws, f"B{rr}", f"=Buffer_GRG!G{9+h}", fmt="2")
        put(ws, f"C{rr}", sol(nm, f"C{rr}", 0), "dec", "int" if integer else "1")
        put(ws, f"D{rr}", sol(nm, f"D{rr}", 0), "dec", "int" if integer else "1")
        put(ws, f"E{rr}", "=D35+C35" if h == 0 else f"=D{rr-1}+C{rr-1}", "con", "1")
        put(ws, f"F{rr}", sol(nm, f"F{rr}", 0), "dec", "2")
        put(ws, f"G{rr}", f"=B{rr}-D{rr}", "con", "2"); put(ws, f"H{rr}", f"=$C$8*B{rr}", "con", "2")
        put(ws, f"I{rr}", f"=D{rr}+C{rr}", "con", "1"); put(ws, f"J{rr}", "=$C$6", "con", "int"); put(ws, f"K{rr}", "=$C$7", "con", "int")
        put(ws, f"L{rr}", f"=D{rr}+$C$5*C{rr}", fmt="1"); put(ws, f"M{rr}", f"=$C$4*L{rr}", fmt="usd2")
        put(ws, f"N{rr}", f"=1-F{rr}/B{rr}", fmt="pct"); put(ws, f"O{rr}", f"=D{rr}-(B{rr}-F{rr})", fmt="1")
    put(ws, "A36", "Total", bold=True)
    for col, fmt in [("B", "1"), ("C", "int"), ("D", "int"), ("F", "2"), ("L", "1"), ("O", "1")]:
        put(ws, f"{col}36", f"=SUM({col}12:{col}35)", "box", fmt)
    put(ws, "M36", "=SUM(M12:M35)", "obj", "usd2")
    put(ws, "E38", "Allowed daily shortfall", bold=True); put(ws, "F38", "=(1-C9)*B36", "con", "2")
    put(ws, "Q4", "Results", "sec")
    res = [("Daily GPU cost", "=M36", "usd"), ("GPU-hours paid", "=L36", "1"), ("Daily coverage (planning demand)", "=1-F36/B36", "pct2"),
           ("Worst-hour shortfall", "=1-MIN(N12:N35)", "pct"), ("Hours with any shortfall", '=COUNTIF(F12:F35,">0.001")', "int"),
           ("Peak active GPUs", "=MAX(D12:D35)", "int"), ("GPU starts per day", "=C36", "int"),
           ("Fixed fleet cost (FixedN all day)", "=FixedN*24*PriceGPU", "usd"), ("Saving vs fixed fleet", "=1-M36/(FixedN*24*PriceGPU)", "pct")]
    for i, (lab, f, fmt) in enumerate(res):
        put(ws, f"Q{5+i}", lab, "box"); put(ws, f"R{5+i}", f, "key", fmt)
    return ws

ws = plan_sheet("Plan_MILP", "Plan_MILP - core model: how many GPUs to run and start in each hour (integer program)",
                "Minimize GPU cost. GPUs started in hour t serve from t+1 (paid warm-up). <= 6 starts/hour, quota 72, >= 99% of the day served, <= 5% short in any hour. The day wraps around midnight.")
note(ws, "Q16", "Solver: minimize M36 by changing C12:D35 and F12:F35")
for i, t in enumerate(["D12:D35 <= E12:E35   (can only run what was running or started last hour)",
                       "F12:F35 >= G12:G35   (shortfall >= demand - active)",
                       "F12:F35 <= H12:H35   (hourly shortfall cap)",
                       "C12:C35 <= J12:J35   (start limit)",
                       "I12:I35 <= K12:K35   (cluster quota)",
                       "F36 <= F38           (daily coverage)",
                       "D12:D35 = integer (starts then come out whole by themselves)",
                       "Engine: Simplex LP. Integer Optimality 0.1% (~20 s). Same as exact optimum."]):
    note(ws, f"Q{17+i}", t)
ch = LineChart(); ch.title = "Planned active GPUs vs planning demand"; ch.height = 8; ch.width = 17
ch.add_data(Reference(ws, min_col=2, min_row=11, max_row=35), titles_from_data=True)
ch.add_data(Reference(ws, min_col=4, min_row=11, max_row=35), titles_from_data=True)
ch.set_categories(Reference(ws, min_col=1, min_row=12, max_row=35))
ch.series[0].graphicalProperties.line.solidFill = "7F7F7F"; ch.series[0].graphicalProperties.line.dashStyle = "dash"
ch.series[1].graphicalProperties.line.solidFill = "C00000"; ch.series[1].graphicalProperties.line.width = 28000
ch.y_axis.title = "GPUs"; ch.x_axis.title = "Hour (UTC)"
ws.add_chart(ch, "Q27")
bc = BarChart(); bc.type = "col"; bc.title = "GPU starts per hour (pre-warming before ramps)"; bc.height = 6; bc.width = 17
bc.add_data(Reference(ws, min_col=3, min_row=11, max_row=35), titles_from_data=True)
bc.set_categories(Reference(ws, min_col=1, min_row=12, max_row=35)); bc.legend = None
ws.add_chart(bc, "Q44")

ws = plan_sheet("LP_Shadow", "LP_Shadow - same model without integer constraints, to read shadow prices",
                "Excel cannot produce a Sensitivity Report when integer constraints are present, so we solve the LP relaxation. Gap to the integer plan = value of branch & bound.", integer=False)
put(ws, "Q16", "Integrality gap (branch & bound)", "sec")
put(ws, "Q17", "Integer plan cost (Plan_MILP)", "box"); put(ws, "R17", "=Plan_MILP!M36", "key", "usd2")
put(ws, "Q18", "LP relaxation cost (this sheet)", "box"); put(ws, "R18", "=M36", "key", "usd2")
put(ws, "Q19", "Cost of whole GPUs (gap)", "box"); put(ws, "R19", "=R17-R18", "key", "usd2")
put(ws, "Q20", "Gap as % of cost", "box"); put(ws, "R20", "=R19/R17", "key", "pct2")
note(ws, "Q21", "Small gap: rounding to whole GPUs costs little here; the LP shadow prices are a good guide.")
put(ws, "Q23", "Key shadow prices (from the Sensitivity Report sheet)", "sec")
header(ws, 24, 17, ["Constraint", "Shadow price"], height=30)
ws.column_dimensions["S"].width = 60
put(ws, "S24", "What it means", "h")
sp = xl_extra.get("shadow", [])
for i, item in enumerate(sp):
    rr = 25 + i
    put(ws, f"Q{rr}", item["label"], "box"); put(ws, f"R{rr}", item["value"], "key", "usd2")
    c = put(ws, f"S{rr}", item["meaning"], "box"); c.alignment = WRAP
if not sp:
    note(ws, "Q25", "(filled in after Solver runs)")

# ======================================================================== MAXMIN
ws = sheet("MaxMin", "MaxMin - with a fixed budget, protect the worst hour (max-min integer program)",
           "Professor's point: serving 99% of the day is not enough if the missing 1% sits in one busy hour. Here finance cuts the budget; we maximize the coverage of the WORST hour.",
           {"A": 7, "B": 11, "C": 12, "D": 9, "E": 11, "F": 11, "G": 11, "H": 10, "I": 9, "J": 9, "K": 10, "L": 10, "M": 13, "N": 10, "O": 10, "P": 10, "Q": 3, "R": 38, "S": 13, "T": 13}, tab="C00000")
for rr, lab, f, fmt, st in [(4, "GPU price $/GPU-h", "=PriceGPU", "usd2", "box"), (5, "Warm-up GPU-h per start", "=WarmUp", "2", "box"),
                            (6, "Max starts per hour", "=MaxStarts", "int", "box"), (7, "Cluster quota", "=ClusterCap", "int", "box"),
                            (8, "Budget cut vs optimal plan", 0.03, "pct", "in"), (9, "Budget ($/day)", "=Plan_MILP!M36*(1-C8)", "usd2", "con")]:
    put(ws, f"A{rr}", lab, bold=True); put(ws, f"C{rr}", f, st, fmt)
put(ws, "A10", "Worst-hour coverage m", bold=True); put(ws, "C10", sol("MaxMin", "C10", 0), "dec", "pct2")
put(ws, "D10", "<- main goal", note=True)
put(ws, "A11", "Objective (with tie-break)", bold=True); put(ws, "C11", "=C10-0.0001*C38", "obj", "0.000000")
put(ws, "D11", "<- Solver maximizes this: the worst hour m, and among plans with the same m the one with the fewest GPU starts (weight 0.0001: checked with HiGHS, it never trades away any m).", note=True)
put(ws, "A12", "All starts whole numbers?", bold=True); put(ws, "C12", "=SUMPRODUCT(ABS(C14:C37-ROUND(C14:C37,0)))<0.001", "key")
put(ws, "D12", "<- must be TRUE. Fewest starts means y = max(0, next hour's x - x), a whole number because x is integer.", note=True)
header(ws, 13, 1, ["Hour", "Planning demand D", "Starts y", "Active x", "Available", "x - m*D (>=0)", "Coverage in hour", "Active + starting",
                   "Max starts", "Quota", "GPU-hours", "Cost $", "Coverage if we min. TOTAL shortfall", "Shortfall u (alt.)", "D - x", "Served"], height=55)
alt_cov = xl_extra.get("maxmin_alt_cov", [None] * 24)
for h in HOURS:
    rr = 14 + h
    put(ws, f"A{rr}", h); put(ws, f"B{rr}", f"=Buffer_GRG!G{9+h}", fmt="2")
    put(ws, f"C{rr}", sol("MaxMin", f"C{rr}", 0), "dec", "int"); put(ws, f"D{rr}", sol("MaxMin", f"D{rr}", 0), "dec", "int")
    put(ws, f"E{rr}", "=D37+C37" if h == 0 else f"=D{rr-1}+C{rr-1}", "con", "1")
    put(ws, f"F{rr}", f"=D{rr}-$C$10*B{rr}", "con", "2")
    put(ws, f"G{rr}", f"=MIN(1,D{rr}/B{rr})", fmt="pct")
    put(ws, f"H{rr}", f"=D{rr}+C{rr}", "con", "1"); put(ws, f"I{rr}", "=$C$6", "con", "int"); put(ws, f"J{rr}", "=$C$7", "con", "int")
    put(ws, f"K{rr}", f"=D{rr}+$C$5*C{rr}", fmt="1"); put(ws, f"L{rr}", f"=$C$4*K{rr}", fmt="usd2")
    put(ws, f"M{rr}", alt_cov[h], fmt="pct")
    put(ws, f"N{rr}", sol("MaxMin", f"N{rr}", 0), "dec", "2"); put(ws, f"O{rr}", f"=B{rr}-D{rr}", "con", "2")
    put(ws, f"P{rr}", f"=MIN(B{rr},D{rr})", fmt="2")
put(ws, "A38", "Total", bold=True)
for col, fmt in [("B", "1"), ("C", "int"), ("D", "int"), ("K", "1"), ("N", "2"), ("P", "1")]:
    put(ws, f"{col}38", f"=SUM({col}14:{col}37)", "box", fmt)
put(ws, "L38", "=SUM(L14:L37)", "con", "usd2")
put(ws, "R4", "Same budget, two ways to spend it", "sec")
header(ws, 5, 18, ["", "Max-min (this sheet)", "Min total shortfall"], height=30)
mm = xl_extra.get("maxmin_alt", {})
rows_mm = [("Daily cost", "=L38", mm.get("cost"), "usd"), ("Daily coverage", "=P38/B38", mm.get("cov"), "pct2"),
           ("Worst-hour coverage", "=MIN(G14:G37)", mm.get("worst"), "pct2"), ("Hours below 93% coverage", '=COUNTIF(G14:G37,"<0.93")', mm.get("h93"), "int")]
_mn = xl_extra.get("maxmin_alt_note", {})
for i, (lab, f1, v2, fmt) in enumerate(rows_mm):
    put(ws, f"R{6+i}", lab, "box"); put(ws, f"S{6+i}", f1, "key", fmt); put(ws, f"T{6+i}", v2, "key", fmt)
note(ws, "R11", "Max-min: maximize C11 (= m - 0.0001 x total starts) by changing C10, C14:D37; F14:F37 >= 0, D <= E, C <= I, H <= J, L38 <= C9, C10 <= 1, D14:D37 integer. Starts come out whole through the tie-break (C12 checks it); declaring them integer too gives the same answer but makes Excel's branch-and-bound run 3+ minutes. HiGHS with both declared integer finds the same worst hour.")
note(ws, "R12", "Alternative (column M, values pasted): minimize total shortfall N38 with the same budget, solved exactly with HiGHS (_build/maxmin_highs.py) because many plans tie and Excel's branch-and-bound stalls. "
         + (f"Of all plans with this minimum total shortfall we show the one with the best worst hour. Every such plan has a worst hour of at most {_mn['best_worst_among_optima']:.1%} and at least {_mn['fewest_h93_among_optima']} hours below 93%." if _mn else ""))
note(ws, "R13", "Both spend the same money. Minimizing total shortfall dumps it in a few ramp hours; max-min spreads it evenly.")
ch = LineChart(); ch.title = "Coverage by hour: max-min vs min-total-shortfall (same budget)"; ch.height = 8; ch.width = 18
ch.add_data(Reference(ws, min_col=7, min_row=13, max_row=37), titles_from_data=True)
ch.add_data(Reference(ws, min_col=13, min_row=13, max_row=37), titles_from_data=True)
ch.set_categories(Reference(ws, min_col=1, min_row=14, max_row=37))
ch.y_axis.numFmt = "0%"; ch.y_axis.scaling.min = 0.8; ch.y_axis.scaling.max = 1.0
ch.series[0].graphicalProperties.line.solidFill = "1F3864"; ch.series[0].graphicalProperties.line.width = 28000
ch.series[1].graphicalProperties.line.solidFill = "C00000"; ch.series[1].graphicalProperties.line.dashStyle = "dash"
ws.add_chart(ch, "R15")

# ======================================================================== SOURCING
ws = sheet("Sourcing", "Sourcing - reserved contract (binary) vs on-demand GPUs vs outsourcing overflow to an API",
           "Make-vs-buy: reserved GPUs are cheaper but paid all 24 hours; on-demand GPUs follow the curve but need a start; an external API absorbs peaks instantly at 3x the price.",
           {"A": 7, "B": 11, "C": 10, "D": 9, "E": 10, "F": 10, "G": 10, "H": 10, "I": 10, "J": 10, "K": 10, "L": 10, "M": 8, "N": 8, "O": 11, "P": 11, "Q": 3, "R": 36, "S": 13}, tab="7030A0")
for rr, lab, f, fmt in [(4, "Reserved $/GPU-h (24h commit)", "=PriceRes", "usd2"), (5, "On-demand $/GPU-h", "=PriceGPU", "usd2"),
                        (6, "Warm-up GPU-h per start", "=WarmUp", "2"), (7, "API $/GPU-h of work", "=PriceAPI", "usd2"),
                        (8, "API max share of an hour", "=APIShare", "pct"), (9, "Min reserved if contract", "=ResMin", "int"),
                        (10, "Cluster quota", "=ClusterCap", "int"), (11, "Max starts per hour", "=MaxStarts", "int"),
                        (12, "Max unserved in one hour", "=HourCap", "pct"), (13, "Daily coverage target", "=CovTarget", "pct")]:
    put(ws, f"A{rr}", lab, bold=True); put(ws, f"C{rr}", f, "box", fmt)
put(ws, "E4", "Sign reserved contract? (0/1)", bold=True); put(ws, "H4", sol("Sourcing", "H4", 0), "dec", "int")
put(ws, "E5", "Reserved GPUs R", bold=True); put(ws, "H5", sol("Sourcing", "H5", 0), "dec", "int")
put(ws, "E6", "R - quota x contract (<= 0)", bold=True); put(ws, "H6", "=H5-C10*H4", "con", "int")
put(ws, "E7", "R - minimum x contract (>= 0)", bold=True); put(ws, "H7", "=H5-C9*H4", "con", "int")
put(ws, "E9", "Reserved cost", bold=True); put(ws, "H9", "=24*C4*H5", "box", "usd")
put(ws, "E10", "On-demand cost", bold=True); put(ws, "H10", "=O46", "box", "usd")
put(ws, "E11", "API overflow cost", bold=True); put(ws, "H11", "=P46", "box", "usd")
put(ws, "E12", "Total daily cost", bold=True); put(ws, "H12", "=H9+H10+H11", "obj", "usd2")
header(ws, 21, 1, ["Hour", "Planning demand D", "Reserved R", "On-demand starts y", "On-demand active x", "On-demand available", "API overflow a",
                   "Unserved u", "Supply R+x+a+u", "Unserved cap", "API cap", "Cluster use R+x+y", "Quota", "Max starts", "On-demand $", "API $"], height=45)
for h in HOURS:
    rr = 22 + h
    put(ws, f"A{rr}", h); put(ws, f"B{rr}", f"=Buffer_GRG!G{9+h}", fmt="2"); put(ws, f"C{rr}", "=$H$5", fmt="int")
    put(ws, f"D{rr}", sol("Sourcing", f"D{rr}", 0), "dec", "int"); put(ws, f"E{rr}", sol("Sourcing", f"E{rr}", 0), "dec", "int")
    put(ws, f"F{rr}", "=E45+D45" if h == 0 else f"=E{rr-1}+D{rr-1}", "con", "1")
    put(ws, f"G{rr}", sol("Sourcing", f"G{rr}", 0), "dec", "2"); put(ws, f"H{rr}", sol("Sourcing", f"H{rr}", 0), "dec", "2")
    put(ws, f"I{rr}", f"=C{rr}+E{rr}+G{rr}+H{rr}", "con", "2"); put(ws, f"J{rr}", f"=$C$12*B{rr}", "con", "2")
    put(ws, f"K{rr}", f"=$C$8*B{rr}", "con", "2"); put(ws, f"L{rr}", f"=C{rr}+E{rr}+D{rr}", "con", "int")
    put(ws, f"M{rr}", "=$C$10", "con", "int"); put(ws, f"N{rr}", "=$C$11", "con", "int")
    put(ws, f"O{rr}", f"=$C$5*(E{rr}+$C$6*D{rr})", fmt="usd2"); put(ws, f"P{rr}", f"=$C$7*G{rr}", fmt="usd2")
put(ws, "A46", "Total", bold=True)
for col, fmt in [("B", "1"), ("D", "int"), ("E", "int"), ("G", "2"), ("H", "2"), ("O", "usd"), ("P", "usd")]:
    put(ws, f"{col}46", f"=SUM({col}22:{col}45)", "box", fmt)
put(ws, "G48", "Allowed unserved (day)", bold=True); put(ws, "H48", "=(1-C13)*B46", "con", "2")
put(ws, "R4", "Comparison", "sec")
for i, (lab, f, fmt) in enumerate([("On-demand only (Plan_MILP)", "=Plan_MILP!M36", "usd"), ("Best mix (this sheet)", "=H12", "usd"),
                                    ("Saving from the mix", "=1-H12/Plan_MILP!M36", "pct"), ("Reserved GPUs", "=H5", "int"),
                                    ("Share of GPU-hours reserved", "=24*H5/(24*H5+E46)", "pct"), ("API work (GPU-h)", "=G46", "1"),
                                    ("Fixed fleet (FixedN) all reserved", "=FixedN*24*C4", "usd"),
                                    ("Saving of mix vs that fleet", "=1-H12/(FixedN*24*C4)", "pct")]):
    put(ws, f"R{5+i}", lab, "box"); put(ws, f"S{5+i}", f, "key", fmt)
note(ws, "R14", "Solver: minimize H12 by changing H4:H5, D22:E45, G22:H45")
note(ws, "R15", "I >= B; H <= J; G <= K; L <= M; D <= N; E <= F; H46 <= H48; H6 <= 0; H7 >= 0;")
note(ws, "R16", "H4 binary; H5 and E22:E45 integer. Engine: Simplex LP.")
note(ws, "R17", "Rule of thumb it rediscovers: reserve a GPU if you need it > 16 h/day ($2 x 24 < $3 x 16).")
ch = BarChart(); ch.type = "col"; ch.grouping = "stacked"; ch.overlap = 100; ch.title = "Capacity mix by hour"; ch.height = 8; ch.width = 17
for col in [3, 5, 7]:
    ch.add_data(Reference(ws, min_col=col, min_row=21, max_row=45), titles_from_data=True)
ch.set_categories(Reference(ws, min_col=1, min_row=22, max_row=45))
for s, colr in zip(ch.series, ["1F3864", "5B9BD5", "C00000"]):
    s.graphicalProperties.solidFill = colr
ws.add_chart(ch, "R19")

# ======================================================================== REACTIVE_EVO
ws = sheet("Reactive_Evo", "Reactive_Evo - tune the best reactive autoscaling rule (Evolutionary solver)",
           "Rule (decided at the start of each hour, using only demand already observed): target for next hour = ROUNDUP((1+h) x [last hour + 2g x (last hour - hour before)]). Shut GPUs down when holding > (1+d) x target.",
           {"A": 11, "B": 6, "C": 10, "D": 10, "E": 10, "F": 10, "G": 10, "H": 9, "I": 10, "J": 10, "K": 8, "L": 10, "M": 3, "N": 34, "O": 12}, tab="ED7D31")
for rr, lab, f, fmt in [(4, "GPU price", "=PriceGPU", "usd2"), (5, "Warm-up GPU-h", "=WarmUp", "2"), (6, "Max starts/hour", "=MaxStarts", "int"),
                        (7, "Cluster quota", "=ClusterCap", "int"), (8, "Coverage target", "=CovTarget", "pct")]:
    put(ws, f"A{rr}", lab, bold=True); put(ws, f"C{rr}", f, "box", fmt)
put(ws, "A11", "Headroom h", bold=True); put(ws, "C11", sol("Reactive_Evo", "C11", 0.10), "dec", "pct")
put(ws, "A12", "Trend weight g", bold=True); put(ws, "C12", sol("Reactive_Evo", "C12", 0.5), "dec", "3")
put(ws, "A13", "Scale-down tol. d", bold=True); put(ws, "C13", sol("Reactive_Evo", "C13", 0.10), "dec", "pct")
note(ws, "D11", "bounds 0-60%"); note(ws, "D12", "bounds 0-1"); note(ws, "D13", "bounds 0-50%")
header(ws, 16, 1, ["Date", "Hour", "Actual demand", "Signal", "Target next hour", "Available", "Active x", "Starts y", "Shortfall", "GPU-hours", "Counted (Tue-Thu)", "Short % (counted)"], height=45)
init = [(0, 21), (0, 22), (0, 23)]
for i, (d, h) in enumerate(init):
    rr = 17 + i
    put(ws, f"A{rr}", f"=Data!A{drow(d,h)}"); put(ws, f"B{rr}", f"=Data!C{drow(d,h)}"); put(ws, f"C{rr}", f"=Data!K{drow(d,h)}", fmt="1")
    for col in "ABC": ws[f"{col}{rr}"].fill = FILL_GREY
put(ws, "D19", "=C18+2*$C$12*(C18-C17)", fmt="1"); put(ws, "E19", "=MIN($C$7,MAX(0,ROUNDUP((1+$C$11)*D19,0)))", fmt="int")
put(ws, "G19", "=MIN($C$7,ROUNDUP((1+$C$11)*C18,0))", fmt="int"); put(ws, "H19", "=MAX(0,MIN($C$6,E19-G19,$C$7-G19))", fmt="int")
for i in range(96):
    rr = 20 + i; d = 1 + i // 24; h = i % 24
    put(ws, f"A{rr}", f"=Data!A{drow(d,h)}"); put(ws, f"B{rr}", f"=Data!C{drow(d,h)}"); put(ws, f"C{rr}", f"=Data!K{drow(d,h)}", fmt="1")
    put(ws, f"D{rr}", f"=C{rr-1}+2*$C$12*(C{rr-1}-C{rr-2})", fmt="1")
    put(ws, f"E{rr}", f"=MIN($C$7,MAX(0,ROUNDUP((1+$C$11)*D{rr},0)))", fmt="int")
    put(ws, f"F{rr}", f"=G{rr-1}+H{rr-1}", fmt="int")
    put(ws, f"G{rr}", f"=MIN($C$7,IF(F{rr}>(1+$C$13)*E{rr-1},E{rr-1},F{rr}))", fmt="int")
    put(ws, f"H{rr}", f"=MAX(0,MIN($C$6,E{rr}-G{rr},$C$7-G{rr}))", fmt="int")
    put(ws, f"I{rr}", f"=MAX(0,C{rr}-G{rr})", fmt="1"); put(ws, f"J{rr}", f"=G{rr}+$C$5*H{rr}", fmt="1")
    put(ws, f"K{rr}", 1 if d >= 2 else 0); put(ws, f"L{rr}", f"=IF(K{rr}=1,I{rr}/C{rr},0)", fmt="pct")
ws.freeze_panes = "A17"
put(ws, "N4", "Tuning results (Tue-Thu, Monday = warm-up)", "sec")
for i, (lab, f, fmt, st) in enumerate([("GPU cost (3 days)", "=$C$4*SUMPRODUCT(J20:J115,K20:K115)", "usd", "obj"),
                                       ("Shortfall (GPU-h)", "=SUMPRODUCT(I20:I115,K20:K115)", "1", "key"),
                                       ("Demand (GPU-h)", "=SUMPRODUCT(C20:C115,K20:K115)", "1", "key"),
                                       ("Coverage (3 days)", "=1-O6/O7", "pct2", "con"),
                                       ("Worst-hour shortfall", "=MAX(L20:L115)", "pct", "key"),
                                       ("Hours with shortfall > 5%", '=COUNTIF(L20:L115,">0.05")', "int", "key"),
                                       ("Fixed fleet cost (3 days)", "=FixedN*72*PriceGPU", "usd", "key"),
                                       ("Cost per day (reactive)", "=O5/3", "usd", "key")]):
    put(ws, f"N{5+i}", lab, "box"); put(ws, f"O{5+i}", f, st, fmt)
for i, t in enumerate(["Solver: minimize O5 by changing C11:C13",
                       "subject to O8 >= C8 (same 99% service target as our plan)",
                       "and 0 <= C11 <= 0.6, 0 <= C12 <= 1, 0 <= C13 <= 0.5.",
                       "Engine: Evolutionary (ROUNDUP, IF, MIN, MAX make the",
                       "model non-smooth, so Simplex and GRG cannot be used).",
                       "Random seed fixed for repeatability; results can vary",
                       "slightly between runs - that is normal for a GA.",
                       "Why tune it? A fair comparison must beat the BEST",
                       "reactive rule, not a weak one."]):
    note(ws, f"N{14+i}", t)

# ======================================================================== BACKTEST_FRI
ws = sheet("Backtest_Fri", "Backtest_Fri - replay all four policies on the real Friday, May 17 (out-of-sample)",
           "Thursday runs as a warm-up so every policy enters Friday in its own natural state. Shortfall carries over as a backlog (MoWay recursion): backlog = MAX(0, backlog + demand - capacity).",
           {"A": 11, "B": 6, "C": 9, "D": 9, "E": 8, "F": 8, "G": 8, "H": 8}, tab="00B050")
pars = [(4, "GPU price", "=PriceGPU", "usd2"), (5, "Warm-up GPU-h", "=WarmUp", "2"), (6, "Max starts/h", "=MaxStarts", "int"),
        (7, "Quota", "=ClusterCap", "int"), (8, "Penalty $/GPU-h", "=PenaltyShort", "usd2"), (9, "Fixed fleet N", "=FixedN", "int"),
        (10, "Reactive h", "=ReactH", "pct"), (11, "Reactive g", "=ReactG", "3"), (12, "Reactive d", "=ReactD", "pct"),
        (13, "Adaptive d", "=AdaptD", "pct"), (14, "Adaptive min", "=AdaptLo", "2"), (15, "Adaptive max", "=AdaptHi", "2")]
for rr, lab, f, fmt in pars:
    put(ws, f"A{rr}", lab, bold=True); put(ws, f"C{rr}", f, "box", fmt)
# metrics table
put(ws, "E3", "Friday, May 17 results", "sec")
header(ws, 4, 5, ["Metric", "", "", "Fixed fleet", "Reactive", "Static plan", "Adaptive plan"], height=30)
for col in "EFG": pass
ws.merge_cells("E4:G4")
for col, w in {"I": 11, "J": 11, "K": 11, "L": 11, "M": 9, "N": 9, "O": 9, "P": 9, "Q": 9, "R": 9, "S": 9, "T": 9}.items():
    ws.column_dimensions[col].width = w
F0, F1 = 50, 73  # Friday rows
X = {"Fixed": "H", "Reactive": "L", "Static plan": "N", "Adaptive plan": "S"}
Y = {"Fixed": None, "Reactive": "M", "Static plan": "O", "Adaptive plan": "T"}
SH = {"Fixed": "U", "Reactive": "V", "Static plan": "W", "Adaptive plan": "X"}
DL = {"Fixed": "AC", "Reactive": "AD", "Static plan": "AE", "Adaptive plan": "AF"}
mrows = ["GPU-hours paid", "GPU cost", "Unserved work (GPU-h)", "Shortfall penalty (assumed)", "GPU cost + shortfall penalty", "Daily coverage",
         "Worst-hour shortfall", "Hours with shortfall > 5%", "Backlog clearing time, max (min, proxy)", "GPU cost saving vs fixed"]
fmts = ["1", "usd", "1", "usd", "usd", "pct2", "pct", "int", "1", "pct"]
for i, lab in enumerate(mrows):
    rr = 5 + i
    put(ws, f"E{rr}", lab, "box"); ws.merge_cells(f"E{rr}:G{rr}")
    for j, pol in enumerate(["Fixed", "Reactive", "Static plan", "Adaptive plan"]):
        col = CL(8 + j)
        x, y, sh, dl = X[pol], Y[pol], SH[pol], DL[pol]
        ystr = f"+$C$5*SUM({y}{F0}:{y}{F1})" if y else ""
        f = {0: f"=SUM({x}{F0}:{x}{F1}){ystr}", 1: f"=$C$4*{col}5", 2: f"=SUMPRODUCT({sh}{F0}:{sh}{F1},$C${F0}:$C${F1})",
             3: f"=$C$8*{col}7", 4: f"={col}6+{col}8", 5: f"=1-{col}7/SUM($C${F0}:$C${F1})", 6: f"=MAX({sh}{F0}:{sh}{F1})",
             7: f'=COUNTIF({sh}{F0}:{sh}{F1},">0.05")', 8: f"=MAX({dl}{F0}:{dl}{F1})", 9: f"=1-{col}6/$H$6"}[i]
        put(ws, f"{col}{rr}", f, "key", fmts[i])
header(ws, 18, 1, ["Date", "Hour", "Actual demand", "Forecast", "Plan x", "Plan y", "Plan x next", "FIXED x",
                   "REACT signal", "REACT target next", "REACT avail", "REACT x", "REACT y", "STATIC x", "STATIC y",
                   "ADAPT ratio (6h)", "ADAPT target next", "ADAPT avail", "ADAPT x", "ADAPT y",
                   "Short% fixed", "Short% react", "Short% static", "Short% adapt",
                   "Backlog fixed", "Backlog react", "Backlog static", "Backlog adapt",
                   "Delay min fixed", "Delay min react", "Delay min static", "Delay min adapt"], height=58)
for c in range(21, 33):
    ws.column_dimensions[CL(c)].width = 9
rows_bt = [(3, h) for h in range(18, 24)] + [(4, h) for h in HOURS] + [(5, h) for h in HOURS]
for i, (d, h) in enumerate(rows_bt):
    rr = 20 + i
    put(ws, f"A{rr}", f"=Data!A{drow(d,h)}"); put(ws, f"B{rr}", f"=Data!C{drow(d,h)}"); put(ws, f"C{rr}", f"=Data!K{drow(d,h)}", fmt="1")
    put(ws, f"D{rr}", f"=INDEX(Forecast!$X$8:$X$31,B{rr}+1)", fmt="1")
    put(ws, f"E{rr}", f"=INDEX(Plan_MILP!$D$12:$D$35,B{rr}+1)", fmt="int")
    put(ws, f"F{rr}", f"=INDEX(Plan_MILP!$C$12:$C$35,B{rr}+1)", fmt="int")
    put(ws, f"G{rr}", f"=INDEX(Plan_MILP!$D$12:$D$35,MOD(B{rr}+1,24)+1)", fmt="int")
    if i < 6:
        for col in "ABCDEFG": ws[f"{col}{rr}"].fill = FILL_GREY
    if i == 5:  # Wed 23:00 - initial state
        put(ws, f"I{rr}", f"=C{rr-1}+2*$C$11*(C{rr-1}-C{rr-2})", fmt="1")
        put(ws, f"J{rr}", f"=MIN($C$7,MAX(0,ROUNDUP((1+$C$10)*I{rr},0)))", fmt="int")
        put(ws, f"L{rr}", f"=MIN($C$7,ROUNDUP((1+$C$10)*C{rr-1},0))", fmt="int")
        put(ws, f"M{rr}", f"=MAX(0,MIN($C$6,J{rr}-L{rr},$C$7-L{rr}))", fmt="int")
        put(ws, f"P{rr}", f"=MIN($C$15,MAX($C$14,SUM(C20:C{rr-1})/SUM(D20:D{rr-1})))", fmt="3")
        put(ws, f"Q{rr}", f"=MIN($C$7,ROUNDUP(G{rr}*P{rr},0))", fmt="int")
        put(ws, f"S{rr}", f"=E{rr}", fmt="int")
        put(ws, f"T{rr}", f"=MAX(0,MIN($C$6,Q{rr}-S{rr},$C$7-S{rr}))", fmt="int")
        for col in ["Y", "Z", "AA", "AB"]: put(ws, f"{col}{rr}", 0, fmt="1")
    if i >= 6:
        put(ws, f"H{rr}", "=$C$9", fmt="int")
        put(ws, f"I{rr}", f"=C{rr-1}+2*$C$11*(C{rr-1}-C{rr-2})", fmt="1")
        put(ws, f"J{rr}", f"=MIN($C$7,MAX(0,ROUNDUP((1+$C$10)*I{rr},0)))", fmt="int")
        put(ws, f"K{rr}", f"=L{rr-1}+M{rr-1}", fmt="int")
        put(ws, f"L{rr}", f"=MIN($C$7,IF(K{rr}>(1+$C$12)*J{rr-1},J{rr-1},K{rr}))", fmt="int")
        put(ws, f"M{rr}", f"=MAX(0,MIN($C$6,J{rr}-L{rr},$C$7-L{rr}))", fmt="int")
        put(ws, f"N{rr}", f"=E{rr}", fmt="int"); put(ws, f"O{rr}", f"=F{rr}", fmt="int")
        put(ws, f"P{rr}", f"=MIN($C$15,MAX($C$14,SUM(C{rr-6}:C{rr-1})/SUM(D{rr-6}:D{rr-1})))", fmt="3")
        put(ws, f"Q{rr}", f"=MIN($C$7,ROUNDUP(G{rr}*P{rr},0))", fmt="int")
        put(ws, f"R{rr}", f"=S{rr-1}+T{rr-1}", fmt="int")
        put(ws, f"S{rr}", f"=MIN($C$7,IF(R{rr}>(1+$C$13)*Q{rr-1},Q{rr-1},R{rr}))", fmt="int")
        put(ws, f"T{rr}", f"=MAX(0,MIN($C$6,Q{rr}-S{rr},$C$7-S{rr}))", fmt="int")
        for sc, xc in zip(["U", "V", "W", "X"], ["H", "L", "N", "S"]):
            put(ws, f"{sc}{rr}", f"=MAX(0,C{rr}-{xc}{rr})/C{rr}", fmt="pct")
        for bc_, xc in zip(["Y", "Z", "AA", "AB"], ["H", "L", "N", "S"]):
            put(ws, f"{bc_}{rr}", f"=MAX(0,{bc_}{rr-1}+C{rr}-{xc}{rr})", fmt="1")
        for dc, bc_, xc in zip(["AC", "AD", "AE", "AF"], ["Y", "Z", "AA", "AB"], ["H", "L", "N", "S"]):
            put(ws, f"{dc}{rr}", f"=IF({xc}{rr}>0,{bc_}{rr}/{xc}{rr}*60,0)", fmt="1")
    if d == 5:
        for col in ["A", "B", "C"]: ws[f"{col}{rr}"].fill = FILL_KEY
ws.freeze_panes = "D20"
ch = LineChart(); ch.title = "Friday May 17: actual demand vs capacity of each policy"; ch.height = 9; ch.width = 22
for col in [3, 8, 12, 14, 19]:
    ch.add_data(Reference(ws, min_col=col, min_row=F0, max_row=F1), titles_from_data=False)
names_ = ["Actual demand", "Fixed fleet", "Reactive", "Static plan", "Adaptive plan"]
from openpyxl.chart.series import SeriesLabel
for s, nm_, colr in zip(ch.series, names_, ["000000", "A6A6A6", "ED7D31", "5B9BD5", "C00000"]):
    s.tx = SeriesLabel(v=nm_); s.graphicalProperties.line.solidFill = colr
    s.graphicalProperties.line.width = 30000 if nm_ in ("Actual demand", "Adaptive plan") else 18000
ch.series[0].graphicalProperties.line.dashStyle = "sysDot"
ch.set_categories(Reference(ws, min_col=2, min_row=F0, max_row=F1))
ch.y_axis.title = "GPUs"; ch.x_axis.title = "Hour (UTC)"
ws.add_chart(ch, "L3")

# ======================================================================== SIM_RESULTS
ws = sheet("Sim_Results", "Sim_Results - Monte Carlo: 1,000 uncertain days (R/03_simulation.R, set.seed(809)) and independent validation on 110,000 new days (R/05)",
           "VALUES PASTED FROM R (snapshot of the delivered run, not live formulas). Demand = forecast x (1 + day shock + hour noise), errors estimated from only 4 weekdays: a scenario analysis of short-term variability, not a measured long-run SLA.",
           {"A": 3, "B": 40, "C": 14, "D": 14, "E": 14, "F": 14, "G": 14, "H": 14, "I": 14, "J": 14, "K": 14, "L": 14, "M": 14}, tab="00B050")
put(ws, "B4", "Policy comparison (averages over 1,000 days unless noted)", "sec")
if sim_summary:
    pols = [r_["policy"] for r_ in sim_summary]
    header(ws, 5, 2, ["Metric"] + pols, height=30)
    metrics = [("gpu_cost_mean", "GPU cost per day (mean)", "usd"), ("gpu_cost_p90", "GPU cost per day (90th pct)", "usd"),
               ("penalized_cost_mean", "GPU cost + shortfall penalty (mean)", "usd"), ("coverage_mean", "Daily coverage (mean)", "pct2"),
               ("p_meet_99", "Share of days meeting 99%", "pct"),
               ("p_meet_both", "Days meeting BOTH rules (99% and no hour > 5% short)", "pct"), ("worst_mean", "Worst-hour shortfall (mean)", "pct"),
               ("worst_p90", "Worst-hour shortfall (90th pct)", "pct"), ("hours_over5_mean", "Hours with shortfall > 5% (mean)", "2"),
               ("delay_p90", "Backlog clearing time, max (min, 90th pct; proxy)", "1"), ("saving_vs_fixed", "GPU cost saving vs fixed fleet", "pct")]
    for i, (key, lab, fmt) in enumerate(metrics):
        rr = 6 + i
        put(ws, f"B{rr}", lab, "box")
        for j, r_ in enumerate(sim_summary):
            put(ws, f"{CL(3+j)}{rr}", float(r_[key]), "key", fmt)
put(ws, "B18", "Efficient frontier: buffer level vs cost and worst-hour risk", "sec")
if sim_frontier:
    header(ws, 19, 2, ["Policy / buffer z", "Avg buffer %", "GPU cost (mean)", "Daily coverage (mean)", "Worst hour (90th pct)", "Days meeting 99%", "Days meeting both rules"], height=30)
    for i, r_ in enumerate(sim_frontier):
        rr = 20 + i
        put(ws, f"B{rr}", r_["label"], "box"); put(ws, f"C{rr}", float(r_["buffer_pct"]), "box", "pct")
        put(ws, f"D{rr}", float(r_["gpu_cost_mean"]), "box", "usd"); put(ws, f"E{rr}", float(r_["coverage_mean"]), "box", "pct2")
        put(ws, f"F{rr}", float(r_["worst_p90"]), "box", "pct"); put(ws, f"G{rr}", float(r_["p_meet_99"]), "box", "pct")
        put(ws, f"H{rr}", float(r_["p_meet_both"]), "box", "pct")
    nF = len(sim_frontier)
    sc = ScatterChart(); sc.title = "Cost vs worst-hour risk (each point = one policy setting)"; sc.style = 13; sc.height = 10; sc.width = 20
    sc.x_axis.title = "GPU cost per day ($)"; sc.y_axis.title = "Worst-hour shortfall, 90th pct"; sc.y_axis.numFmt = "0%"
    groups = {}
    for i, r_ in enumerate(sim_frontier):
        groups.setdefault(r_["group"], []).append(20 + i)
    colors = {"Static plan": "5B9BD5", "Adaptive plan": "C00000", "Fixed fleet": "7F7F7F", "Reactive": "ED7D31"}
    for g, rws in groups.items():
        xs = Reference(ws, min_col=4, min_row=min(rws), max_row=max(rws)); ys = Reference(ws, min_col=6, min_row=min(rws), max_row=max(rws))
        s = Series(ys, xs, title=g); s.marker.symbol = "circle"; s.marker.size = 8
        s.marker.graphicalProperties.solidFill = colors.get(g, "000000"); s.marker.graphicalProperties.line.solidFill = colors.get(g, "000000")
        if len(rws) > 1: s.graphicalProperties.line.solidFill = colors.get(g, "000000")
        else: s.graphicalProperties.line.noFill = True
        sc.series.append(s)
    sc.x_axis.scaling.min = 3300; sc.y_axis.scaling.min = 0
    ws.add_chart(sc, "I4")
H0 = 20 + len(sim_frontier) + 2   # histogram block starts below the frontier table
if sim_hist:
    put(ws, f"B{H0}", "Distribution of daily GPU cost (number of days out of 1,000)", "sec")
    keys = [k for k in sim_hist[0].keys() if k != "bin"]
    header(ws, H0 + 1, 2, ["Daily GPU cost bin"] + keys, height=30)
    for i, r_ in enumerate(sim_hist):
        rr = H0 + 2 + i
        put(ws, f"B{rr}", r_["bin"], "box")
        for j, k in enumerate(keys):
            put(ws, f"{CL(3+j)}{rr}", int(float(r_[k])), "box", "int")
    bc = BarChart(); bc.type = "col"; bc.title = "Daily GPU cost across 1,000 simulated days"; bc.height = 8; bc.width = 20
    for j in range(len(keys)):
        bc.add_data(Reference(ws, min_col=3 + j, min_row=H0 + 1, max_row=H0 + 1 + len(sim_hist)), titles_from_data=True)
    bc.set_categories(Reference(ws, min_col=2, min_row=H0 + 2, max_row=H0 + 1 + len(sim_hist)))
    for s, colr in zip(bc.series, ["7F7F7F", "ED7D31", "5B9BD5", "C00000"]):
        s.graphicalProperties.solidFill = colr
    ws.add_chart(bc, "I27")
C0 = H0 + 2 + len(sim_hist) + 2 if sim_hist else H0
if sim_check:
    put(ws, f"B{C0}", "Check: R replay of Friday matches the Excel Backtest_Fri sheet", "sec")
    header(ws, C0 + 1, 2, ["Policy", "GPU cost (R)", "Coverage (R)", "Worst hour (R)"], height=30)
    for i, r_ in enumerate(sim_check):
        rr = C0 + 2 + i
        put(ws, f"B{rr}", r_["policy"], "box"); put(ws, f"C{rr}", float(r_["gpu_cost"]), "box", "usd")
        put(ws, f"D{rr}", float(r_["coverage"]), "box", "pct2"); put(ws, f"E{rr}", float(r_["worst"]), "box", "pct")
P0 = C0 + 2 + len(sim_check) + 2 if sim_check else C0
_nv = lambda v, fm: ("n/a", None) if v in ("", "NA") else (float(v), fm)
def ci_txt(lo, hi, d=1):
    if lo in (None, "", "NA"): return ""
    return f"{100*float(lo):.{d}f}-{100*float(hi):.{d}f}%"
def vrow(pr, g, extra=False):
    for r_ in v_ind:
        if r_["promise"] == SHORT.get(pr, pr) and r_["group"] == g and (("extra" in r_["label"]) == extra): return r_
def vmeas(pr, r_):
    if pr.startswith("99% of the work"): return r_["coverage_mean"], None, None, r_["rep_cov"]
    if pr.startswith("99% on"): return r_["p_meet_99"], r_["p99_lo"], r_["p99_hi"], r_["rep_p99"]
    return r_["p_meet_both"], r_["both_lo"], r_["both_hi"], r_["rep_both"]
STRICT = "99% AND no hour >5% short, 9 days in 10"
if sim_prom:
    put(ws, f"B{P0}", "Same service promise: cheapest setting of each policy on the 1,000 days, then FROZEN and re-tested on new days (R/05, Ruiyan Ma)", "sec")
    header(ws, P0 + 1, 2, ["Service promise", "Policy", "Chosen setting", "GPU cost per day (1,000 days)", "Promise measure (1,000 days)",
                           "95% interval (1,000 days)", "10,000 new days (seed 2026)", "95% interval (new days)",
                           "100,000 more days (10 seeds)", "Verdict on new days", "Saving vs fixed fleet, same promise"], height=55)
    rows_ = []
    for r_ in sim_prom:
        rows_.append((r_["promise"], r_["group"], r_["label"], r_["gpu_cost_mean"], r_["value"], r_["value_lo"], r_["value_hi"],
                      vrow(r_["promise"], r_["group"]), r_["saving_vs_matched_fixed"]))
        if r_["promise"] == STRICT and r_["group"] == "Reactive":
            ex = vrow(STRICT, "Adaptive plan", extra=True)
            if ex:
                lo_, hi_ = wilson_py(float(ex["orig_both"]), 1000)
                fx_ = next(float(q["gpu_cost_mean"]) for q in sim_prom if q["promise"] == STRICT and q["group"] == "Fixed fleet")
                rows_.append((STRICT, "Adaptive plan (safety option)", "z = 2", ex["orig_cost"], ex["orig_both"], lo_, hi_, ex,
                              1 - float(ex["orig_cost"]) / fx_))
    for k_, (pr, g, lab, cost, val_, lo_, hi_, vr, sav) in enumerate(rows_):
        rr = P0 + 2 + k_; PROM_ROW[(pr, g)] = rr
        d_ = 2 if pr.startswith("99% of the work") else 1
        put(ws, f"B{rr}", pr, "box"); put(ws, f"C{rr}", g, "box"); put(ws, f"D{rr}", lab, "box")
        put(ws, f"E{rr}", float(cost), "box", "usd"); put(ws, f"F{rr}", float(val_), "box", "pct2" if d_ == 2 else "pct")
        put(ws, f"G{rr}", ci_txt(lo_, hi_, d_), "box")
        if vr:
            nv, nlo, nhi, rep = vmeas(pr, vr)
            put(ws, f"H{rr}", float(nv), "box", "pct2" if d_ == 2 else "pct"); put(ws, f"I{rr}", ci_txt(nlo, nhi, d_), "box")
            put(ws, f"J{rr}", float(rep), "box", "pct2" if d_ == 2 else "pct")
            put(ws, f"K{rr}", vr["verdict"].replace("PASS (robust)", "keeps promise"), "box")
        put(ws, f"L{rr}", float(sav), "box", "pct")
    nb = P0 + 2 + len(rows_)
    note(ws, f"B{nb}", "Promise measure = average coverage (first promise) or share of days meeting it. 'Both rules' = 99% of the day AND no hour more than 5% short, on the same day. 95% intervals: Wilson for shares of days, mean +/- 1.96 s.e. for coverage.")
    note(ws, f"B{nb+1}", "Validation rule: each setting is frozen at the value chosen on the 1,000 days; only the demand days are new; nothing is re-tuned. 'Keeps promise' = new-day estimate, 100,000-day mean and the lower 95% bound all meet the target.")
    P_END = nb + 3
else:
    P_END = P0

# Model risk: strict-promise settings under stress (R/05 Part 3)
SC = [("Same error model (seed 2026)", "Same error model"), ("Whole day -11% (Friday-like)", "Whole day 11% below"),
      ("Hour errors autocorrelated (rho = 0.6)", "Hour errors autocorrelated"), ("Hour errors heavy-tailed (Laplace)", "Hour errors heavy-tailed"),
      ("Day-level error s.d. x1.5", "Day-level errors x1.5"), ("Whole day +5% above forecast", "Whole day 5% above")]
STRICT_SET = [("Adaptive plan", "z = 1.75"), ("Static plan", "z = 2"), ("Fixed fleet", "N = 63"), ("Reactive", "headroom 37%"),
              ("Adaptive plan", "z = 2 (extra check)")]
S0 = P_END
if v_str:
    put(ws, f"B{S0}", "Model risk: the strictest-promise settings on the same 10,000 new days when the error model is wrong (R/05 Part 3)", "sec")
    header(ws, S0 + 1, 2, ["Setting", "Measure"] + [lab for _, lab in SC], height=42)
    rr = S0 + 2
    for key, fm in [("p_meet_both", "pct"), ("gpu_cost_mean", "usd")]:
        for g, lab in STRICT_SET:
            nm_ = f"{g}, {lab.replace(' (extra check)', ' (safety option)')}"
            put(ws, f"B{rr}", nm_, "box"); put(ws, f"C{rr}", "Days meeting both rules" if key == "p_meet_both" else "GPU cost per day", "box")
            for j_, (sc, _) in enumerate(SC):
                r_ = next((q for q in v_str if q["scenario"] == sc and q["promise"].startswith("Joint") and q["group"] == g and q["label"] == lab), None)
                if not r_: continue
                v_ = float(r_[key]); col_ = CL(4 + j_)
                put(ws, f"{col_}{rr}", v_, ("bad" if v_ < 0.9 else "box") if key == "p_meet_both" else "box", fm)
                STRESS_CELL[(g, lab, sc, key)] = f"{col_}{rr}"
            rr += 1
    note(ws, f"B{rr}", "Red = below the 90% promise. Same seed-2026 days with one change each; hour-error variants keep the same standard deviation. The day-level error s.d. (4.2%) comes from only four day means (95% interval about 2.4%-15.7%), and the real Friday was a -2.6 s.d. day under it.")
    rr += 2
    if v_need:
        put(ws, f"B{rr}", "Buffer needed to restore the strictest promise under each stress (cheapest setting meeting both rules on >= 90% of days; R/05 Part 3b)", "sec")
        header(ws, rr + 1, 2, ["Stress", "Adaptive plan", "Static plan", "Fixed fleet", "Best planned vs fixed"], height=30)
        rr += 2
        for sc in ["Day-level error s.d. x1.5", "Hour errors heavy-tailed (Laplace)", "Whole day +5% above forecast"]:
            put(ws, f"B{rr}", dict(SC)[sc], "box"); best_ = {}
            for j_, g in enumerate(["Adaptive plan", "Static plan", "Fixed fleet"]):
                ok_ = sorted([q for q in v_need if q["scenario"] == sc and q["group"] == g and float(q["p_meet_both"]) >= 0.9], key=lambda q: float(q["gpu_cost_mean"]))
                if ok_:
                    q = ok_[0]; best_[g] = float(q["gpu_cost_mean"])
                    kn = f"{float(q['knob']):g} GPUs" if g == "Fixed fleet" else f"z = {float(q['knob']):g}"
                    txt = f"{kn}: ${float(q['gpu_cost_mean']):,.0f} ({100*float(q['p_meet_both']):.1f}%)"
                else: txt = "not reached (z up to 2.5)" if g != "Fixed fleet" else "not reached"
                put(ws, f"{CL(3+j_)}{rr}", txt, "box")
            pl_ = [best_[g] for g in ["Adaptive plan", "Static plan"] if g in best_]
            if pl_ and "Fixed fleet" in best_: put(ws, f"F{rr}", min(pl_) / best_["Fixed fleet"] - 1, "box", "pct")
            rr += 1
        note(ws, f"B{rr}", "The planned policies stay 13-15% below a fixed fleet that keeps the same promise; what moves is the buffer. Only the adaptive plan can absorb a whole-day shift.")
        rr += 2
    S_END = rr
else:
    S_END = S0

# Correction check (R/05 Part 4) and Friday replay (Part 5)
rr = S_END
def knob_txt(g, k):
    k = float(k)
    return f"N = {k:g}" if g == "Fixed fleet" else (f"headroom {100*k:.0f}%" if g == "Reactive" else f"z = {k:g}")
if v_res:
    put(ws, f"B{rr}", "Correction check: re-select the cheapest setting on the 10,000 new days, confirm on the other 100,000 (R/05 Part 4)", "sec")
    header(ws, rr + 1, 2, ["Service promise", "Policy", "Chosen on 1,000 days", "Cost (1,000 days)", "Re-selected on 10,000 days",
                           "Cost (100,000 days)", "Promise measure (100,000 days)", "Saving vs fixed fleet (100,000 days)"], height=55)
    rr += 2
    for q in v_res:
        pr = LONG.get(q["promise"], q["promise"])
        put(ws, f"B{rr}", pr, "box"); put(ws, f"C{rr}", q["group"], "box")
        put(ws, f"D{rr}", knob_txt(q["group"], q["original_knob"]), "box"); put(ws, f"E{rr}", float(q["original_cost"]), "box", "usd")
        ch_ = abs(float(q["reselected_knob"]) - float(q["original_knob"])) > 1e-9
        put(ws, f"F{rr}", knob_txt(q["group"], q["reselected_knob"]), "key" if ch_ else "box")
        put(ws, f"G{rr}", float(q["confirm_cost_B"]), "box", "usd")
        put(ws, f"H{rr}", float(q["metric_B"]), "box", "pct2" if pr.startswith("99% of the work") else "pct")
        put(ws, f"I{rr}", float(q["saving_vs_matched_fixed_B"]), "box", "pct")
        rr += 1
    note(ws, f"B{rr}", "Shaded = a different setting with more days. 1,000 days give about +/-1.9 points on a pass rate, too little to rank settings near 90%: at the strictest promise adaptive and static are a tie (within 1%). The 12-15% saving vs a fixed fleet holds.")
    rr += 2
if v_fri:
    put(ws, f"B{rr}", "Real Friday, May 17: every chosen setting replayed on the observed demand (R/05 Part 5; R/04 prints the same)", "sec")
    header(ws, rr + 1, 2, ["Service promise", "Policy", "Setting", "GPU cost", "Daily coverage", "Worst hour short", "Worst hour (UTC)",
                           "Meets daily rule", "Meets both rules"], height=42)
    rr += 2
    for q in v_fri:
        if q["promise"].startswith("Base"): continue
        put(ws, f"B{rr}", LONG.get(q["promise"], q["promise"]), "box"); put(ws, f"C{rr}", q["group"], "box")
        put(ws, f"D{rr}", q["label"].replace(" (extra check)", " (safety option)"), "box")
        put(ws, f"E{rr}", float(q["gpu_cost"]), "box", "usd2"); put(ws, f"F{rr}", float(q["coverage"]), "box", "pct2")
        put(ws, f"G{rr}", float(q["worst"]), "bad" if float(q["worst"]) > 0.05 + 1e-12 else "box", "pct2")
        put(ws, f"H{rr}", "-" if q["worst_hour_utc"] in ("", "NA") else f"{int(float(q['worst_hour_utc'])):02d}:00", "box")
        put(ws, f"I{rr}", "yes" if q["daily_ok"] == "TRUE" else "no", "box"); put(ws, f"J{rr}", "yes" if q["both_ok"] == "TRUE" else "no", "box")
        rr += 1
    note(ws, f"B{rr}", "One observed day cannot measure reliability, but it shows why the hourly rule matters: a setting can serve 99% of the day and still leave one hour far short.")

# ======================================================================== SENSITIVITY
ws = sheet("Sensitivity", "Sensitivity - when would our advice change?",
           "Part A re-solves the Excel integer program for each value (Solver run automatically). Part B re-runs the R simulation. Part C summarizes the decision rules.",
           {"A": 3, "B": 34, "C": 13, "D": 13, "E": 13, "F": 13, "G": 13, "H": 13, "I": 13, "J": 3, "K": 34, "L": 13, "M": 13, "N": 13, "O": 13, "P": 13, "Q": 13}, tab="FFC000")
put(ws, "B4", "A. Re-solving the Solver models (Excel)", "sec")
rr = 5
SWEEP_FILES = [("output/excel_sweeps_plan.csv", ["Setting", "Daily GPU cost", "Worst-hour shortfall", "Daily coverage", "Peak GPUs", "GPU starts/day", "Solver code"],
                ["setting", "cost", "worst", "cov", "peak", "starts", "code"], [None, "usd", "pct", "pct2", "int", "int", "int"]),
               ("output/excel_sweeps_sourcing.csv", ["Setting", "Total daily cost", "Saving vs on-demand only", "Reserved GPUs", "Contract signed", "API work (GPU-h)", "Solver code"],
                ["setting", "cost", "saving", "reserved", "signed", "api", "code"], [None, "usd", "pct", "int", "int", "1", "int"])]
for fpath, heads, keys, fmts_ in SWEEP_FILES:
    data_ = rcsv(fpath)
    if not data_:
        continue
    groups = []
    for r_ in data_:
        if not groups or groups[-1][0] != r_["sweep"]:
            groups.append((r_["sweep"], []))
        groups[-1][1].append(r_)
    for gname, items in groups:
        put(ws, f"B{rr}", gname, bold=True); rr += 1
        header(ws, rr, 2, heads, height=30); rr += 1
        for it in items:
            for j, (k, fm) in enumerate(zip(keys, fmts_)):
                v = it[k]
                try:
                    v = float(v)
                except ValueError:
                    pass
                if k == "setting" and isinstance(v, float):
                    fm = "0.0%" if any(w_ in gname.lower() for w_ in ["target", "cap"]) else "#,##0.00"
                put(ws, f"{CL(2+j)}{rr}", v, "box", fm)
            rr += 1
        rr += 1
note(ws, f"B{rr}", "Solver codes: 0 = optimal; 14 = integer optimum within 0.1% tolerance; 5 = infeasible (no plan meets the rules). An exact re-solve (Ruiyan Ma, validation_python/) finds 20 of the 29 points exact and 8 at most $1.50 above the optimum.")
note(ws, f"B{rr+1}", "HiGHS = same Plan_MILP model solved exactly in Python (_build/plans_by_buffer_highs.py): Excel took >10 min at z = 0.5. Check: z = 0 gives $3,469.50 in both; z = 0.25 gives $3,522.00 in Excel vs $3,520.50 exact.")
rr += 2
put(ws, "K4", "B. Re-running the simulation (R) - values pasted from output/sim_sensitivity.csv", "sec")
rr2 = 5
if sim_sens:
    groups = []
    for r_ in sim_sens:
        if not groups or groups[-1][0] != r_["sweep"]:
            groups.append((r_["sweep"], []))
        groups[-1][1].append(r_)
    for gname, items in groups:
        put(ws, f"K{rr2}", gname, bold=True); rr2 += 1
        header(ws, rr2, 11, ["Setting", "Policy", "GPU cost", "Coverage", "Worst hr P90", "Days >= 99%", "Backlog clear P90 (min)"], height=30); rr2 += 1
        for it in items:
            vals = [it["setting"], it["policy"], float(it["gpu_cost_mean"]), float(it["coverage_mean"]), float(it["worst_p90"]), float(it["p_meet_99"]), float(it["delay_p90"])]
            for j, (v, fmt) in enumerate(zip(vals, [None, None, "usd", "pct2", "pct", "pct", "1"])):
                put(ws, f"{CL(11+j)}{rr2}", v, "box", fmt)
            rr2 += 1
        rr2 += 1
rr = max(rr, rr2) + 1
put(ws, f"B{rr}", "C. Decision rules: when the recommendation changes", "sec"); rr += 1
header(ws, rr, 2, ["If ...", "", "", "then ...", "", "", "", "Evidence"], height=30)
ws.merge_cells(f"B{rr}:D{rr}"); ws.merge_cells(f"E{rr}:H{rr}"); rr += 1
for a, b, c in xl_extra.get("rules", []):
    put(ws, f"B{rr}", a, "box").alignment = WRAP; ws.merge_cells(f"B{rr}:D{rr}")
    put(ws, f"E{rr}", b, "box").alignment = WRAP; ws.merge_cells(f"E{rr}:H{rr}")
    put(ws, f"I{rr}", c, "box").alignment = WRAP
    ws.row_dimensions[rr].height = max(48, 15 * max(math.ceil(len(b) / 52), math.ceil(len(c) / 11), math.ceil(len(a) / 38)) + 8)
    rr += 1

# ======================================================================== STARTUP_CPM
ws = sheet("Startup_CPM", "Startup_CPM - is it worth paying to make a GPU start faster? (critical path + crashing LP)",
           "Like Olan Builders: activities with predecessors, normal and fastest durations, and a cost per minute saved. Durations and costs are illustrative engineering estimates.",
           {"A": 5, "B": 36, "C": 13, "D": 10, "E": 10, "F": 10, "G": 12, "H": 10, "I": 10, "J": 10, "K": 10, "L": 3, "M": 10, "N": 10, "O": 3, "P": 40, "Q": 13}, tab="7030A0")
put(ws, "B4", "Target start-up time (minutes)", bold=True); put(ws, "C4", 15, "in", "int")
put(ws, "B5", "GPU starts per day (Plan_MILP)", bold=True); put(ws, "C5", "=Plan_MILP!C36", "box", "int")
header(ws, 7, 1, ["ID", "Activity (one GPU joining the cluster)", "Predecessors", "Normal (min)", "Fastest (min)", "Max cut", "$ per min cut (per start)",
                  "Cut [decision]", "Duration", "Start [decision]", "Finish", "", "ES normal", "EF normal"], height=45)
acts = [("A", "Request and allocate a GPU VM", "-", 8, 3, 0.60), ("B", "Boot OS and GPU drivers", "A", 4, 2, 0.20),
        ("C", "Pull serving container image", "B", 5, 1, 0.10), ("D", "Download model weights (~70 GB, FP8)", "B", 12, 3, 0.25),
        ("E", "Load weights into GPU memory", "C, D", 6, 2, 0.40), ("F", "Warm-up / compile CUDA graphs", "E", 3, 1, 0.30),
        ("G", "Health check, join load balancer", "F", 2, 1, 0.05)]
for i, (aid, nm_, pred, nrm, fast, cost) in enumerate(acts):
    rr = 8 + i
    put(ws, f"A{rr}", aid, bold=True); put(ws, f"B{rr}", nm_); put(ws, f"C{rr}", pred)
    put(ws, f"D{rr}", nrm, "in", "int"); put(ws, f"E{rr}", fast, "in", "int"); put(ws, f"F{rr}", f"=D{rr}-E{rr}", "con", "int")
    put(ws, f"G{rr}", cost, "in", "usd2"); put(ws, f"H{rr}", sol("Startup_CPM", f"H{rr}", 0), "dec", "1")
    put(ws, f"I{rr}", f"=D{rr}-H{rr}", fmt="1"); put(ws, f"J{rr}", sol("Startup_CPM", f"J{rr}", 0), "dec", "1")
    put(ws, f"K{rr}", f"=J{rr}+I{rr}", fmt="1")
es = {"A": "0", "B": "N8", "C": "N9", "D": "N9", "E": "MAX(N10,N11)", "F": "N12", "G": "N13"}
for i, (aid, *_rest) in enumerate(acts):
    rr = 8 + i
    put(ws, f"M{rr}", f"={es[aid]}", fmt="int"); put(ws, f"N{rr}", f"=M{rr}+D{rr}", fmt="int")
put(ws, "M16", "Normal time", bold=True); put(ws, "N16", "=N14", "key", "int")
note(ws, "M17", "Critical path A-B-D-E-F-G")
put(ws, "B17", "Precedence constraints: start of successor >= finish of predecessor", "sec")
header(ws, 18, 2, ["Link", "Start of successor", "Finish of predecessor"], height=30)
links = [("A -> B", "J9", "K8"), ("B -> C", "J10", "K9"), ("B -> D", "J11", "K9"), ("C -> E", "J12", "K10"),
         ("D -> E", "J12", "K11"), ("E -> F", "J13", "K12"), ("F -> G", "J14", "K13")]
for i, (lab, s_, f_) in enumerate(links):
    rr = 19 + i
    put(ws, f"B{rr}", lab, "box"); put(ws, f"C{rr}", f"={s_}", "con", "1"); put(ws, f"D{rr}", f"={f_}", "con", "1")
put(ws, "B27", "Start-up time with cuts (finish of G)", bold=True); put(ws, "C27", "=K14", "con", "1")
put(ws, "B28", "Cost of cuts per GPU start ($)", bold=True); put(ws, "C28", "=SUMPRODUCT(G8:G14,H8:H14)", "obj", "usd2")
put(ws, "B29", "Cost of cuts per day ($)", bold=True); put(ws, "C29", "=C28*C5", "key", "usd")
cpm = xl_extra.get("cpm", {})
put(ws, "P4", "Decision: is faster start-up worth it?", "sec")
for i, (lab, v, fmt) in enumerate([("Shadow price of the target ($ per extra minute allowed)", cpm.get("shadow"), "usd2"),
                                   ("Cost per day to reach the target", "=C29", "usd"),
                                   ("Simulated value of zero lead time ($/day, adaptive plan)", cpm.get("value"), "usd"),
                                   ("Net value per day", "=Q7-Q6" if cpm.get("value") is not None else None, "usd")]):
    put(ws, f"P{5+i}", lab, "box").alignment = WRAP; put(ws, f"Q{5+i}", v, "key", fmt)
    ws.row_dimensions[5 + i].height = 30
for i, t in enumerate(["Solver: minimize C28 by changing H8:H14, J8:J14",
                       "subject to C19:C25 >= D19:D25 (precedence), C27 <= C4,",
                       "H8:H14 <= F8:F14. Engine: Simplex LP (Sensitivity Report).",
                       "As in Olan Builders, only activities on the critical path",
                       "are worth cutting, and the shadow price of the deadline",
                       "rises each time a cheaper cut is used up.",
                       "Link to the plan: if a GPU can start in ~15 minutes, a GPU",
                       "requested at the top of the hour serves most of that hour,",
                       "which is close to the 'lead time 0' case in the simulation."]):
    note(ws, f"P{11+i}", t)

# ======================================================================== DASHBOARD
ws = wb.create_sheet("Dashboard", 1)
ws.sheet_view.showGridLines = False
ws.sheet_properties.tabColor = "C00000"
for col, w in {"A": 3, "B": 52, "C": 15, "D": 15, "E": 15, "F": 15, "G": 3, "H": 15, "I": 15, "J": 15, "K": 15, "L": 15, "M": 15}.items():
    ws.column_dimensions[col].width = w
ws["A1"] = "Dashboard - recommendation for tomorrow's GPU schedule"; ws["A1"].font = F_TITLE
for c in range(1, 14): ws.cell(row=1, column=c).fill = FILL_T
ws.row_dimensions[1].height = 26
ws["A2"] = "Example day: Friday, May 17, 2024 (plan made Thursday night from Mon-Thu data). Costs are per day for one 72-GPU cluster."; ws["A2"].font = F_SUB
put(ws, "B4", "Recommendation", "sec")
rec = xl_extra.get("recommendation", ["(filled in after the analysis runs)"])
for i, line in enumerate(rec):
    c = put(ws, f"B{5+i}", line); c.alignment = Alignment(wrap_text=True, vertical="top"); ws.merge_cells(f"B{5+i}:F{5+i}")
    ws.row_dimensions[5 + i].height = max(32, 15 * math.ceil(len(line) / 95) + 6)
r0 = 5 + len(rec) + 1
put(ws, f"B{r0}", "Real Friday, May 17 (Backtest_Fri, live formulas)", "sec")
header(ws, r0 + 1, 2, ["Metric", "Fixed fleet", "Reactive", "Static plan", "Adaptive plan"], height=30)
for i, (lab, fmt) in enumerate([("GPU cost", "usd"), ("Daily coverage", "pct2"), ("Worst-hour shortfall", "pct"),
                                ("Hours with shortfall > 5%", "int"), ("GPU cost saving vs fixed", "pct")]):
    rr = r0 + 2 + i
    src = {0: 6, 1: 10, 2: 11, 3: 12, 4: 14}[i]
    put(ws, f"B{rr}", lab, "box")
    for j in range(4):
        put(ws, f"{CL(3+j)}{rr}", f"=Backtest_Fri!{CL(8+j)}{src}", "key", fmt)
r1 = r0 + 8
put(ws, f"B{r1}", "1,000 simulated days (Sim_Results, from R)", "sec")
if sim_summary:
    header(ws, r1 + 1, 2, ["Metric"] + [r_["policy"] for r_ in sim_summary], height=30)
    for i, (key, lab, fmt) in enumerate([("gpu_cost_mean", "GPU cost per day (mean)", "usd"), ("coverage_mean", "Daily coverage (mean)", "pct2"),
                                         ("p_meet_99", "Share of days meeting 99%", "pct"), ("p_meet_both", "Days meeting both rules (99% and no hour > 5% short)", "pct"),
                                         ("worst_mean", "Worst-hour shortfall (mean)", "pct"),
                                         ("worst_p90", "Worst-hour shortfall (90th pct)", "pct"), ("saving_vs_fixed", "GPU cost saving vs fixed fleet", "pct")]):
        rr = r1 + 2 + i
        put(ws, f"B{rr}", lab, "box")
        for j, r_ in enumerate(sim_summary):
            put(ws, f"{CL(3+j)}{rr}", f"=Sim_Results!{CL(3+j)}{6 + [m[0] for m in metrics].index(key)}", "key", fmt)
rk = r1 + 10
_mk = [m[0] for m in metrics] if sim_summary else []
def _srow(key): return 6 + _mk.index(key)
GR = ["Adaptive plan", "Static plan", "Fixed fleet", "Reactive"]
P_NAMES = list(dict.fromkeys(r_["promise"] for r_ in sim_prom)) if sim_prom else []
_num = lambda v: None if v in ("", "NA", None) else float(v)
put(ws, f"B{rk}", "Same service promise: cheapest setting of each policy (GPU cost per day, 1,000 simulated days)", "sec")
header(ws, rk + 1, 2, ["Service promise", "Adaptive plan", "Static plan", "Fixed fleet", "Reactive"], height=30)
rr = rk + 2
for pr in P_NAMES:
    recs = {r_["group"]: r_ for r_ in sim_prom if r_["promise"] == pr}
    costs = {g: _num(recs[g]["gpu_cost_mean"]) for g in GR if _num(recs[g]["gpu_cost_mean"]) is not None}
    order = sorted(costs, key=costs.get); best = order[0]
    tie = len(order) > 1 and costs[order[1]] / costs[best] - 1 < 0.005
    put(ws, f"B{rr}", pr, "box", bold=True)
    for j, g in enumerate(GR):
        put(ws, f"{CL(3+j)}{rr}", f"=Sim_Results!E{PROM_ROW[(pr, g)]}" if g in costs else "not reached",
            "key" if (g == best or (tie and g == order[1])) else "box", "usd")
    sv = _num(recs[best]["saving_vs_matched_fixed"])
    txt = (f"{best.split()[0]} and {order[1].split()[0].lower()} tie (${costs[order[1]] - costs[best]:,.0f}/day apart): {sv:.0%} below a fixed fleet" if tie
           else f"{best} cheapest: {sv:.0%} below a fixed fleet with this promise")
    put(ws, f"B{rr+1}", txt, note=True)
    for j, g in enumerate(GR):
        c = put(ws, f"{CL(3+j)}{rr+1}", recs[g]["label"] if g in costs else "", note=True); c.alignment = CENTER
    rr += 2
put(ws, f"B{rr}", "Current practice A: fixed fleet sized for the peak (66 GPUs)", "box")
put(ws, f"E{rr}", f"=Sim_Results!C{_srow('gpu_cost_mean')}", "box", "usd")
rr += 1
note(ws, f"B{rr}", "Shaded = cheapest for that promise (both shaded = a tie, within 0.5%). 'Both rules' = the day serves 99% AND no hour is more than 5% short, on the same day.")
note(ws, f"B{rr+1}", "Independent validation (R/05, Ruiyan Ma): every setting frozen and re-run on 10,000 + 100,000 new days; all 12 keep their promise (Sim_Results). Pass rates assume our 4-weekday error model.")
rr += 3
if STRESS_CELL:
    put(ws, f"B{rr}", "Strictest promise: what if the error model is wrong? (10,000 new days each, R/05)", "sec")
    DS = [("Same error model (seed 2026)", "Same error model"), ("Whole day -11% (Friday-like)", "Whole day 11% below"),
          ("Whole day +5% above forecast", "Whole day 5% above"), ("Day-level error s.d. x1.5", "Day-level errors x1.5")]
    header(ws, rr + 1, 2, ["Setting"] + [lab for _, lab in DS], height=30)
    rr += 2
    for g, lab, key, fm, txt in [("Adaptive plan", "z = 1.75", "p_meet_both", "pct", "Adaptive z = 1.75: days meeting both rules"),
                                 ("Static plan", "z = 2", "p_meet_both", "pct", "Static z = 2: days meeting both rules"),
                                 ("Adaptive plan", "z = 2 (extra check)", "p_meet_both", "pct", "Adaptive z = 2 (safety option): days meeting both rules"),
                                 ("Adaptive plan", "z = 1.75", "gpu_cost_mean", "usd", "Adaptive z = 1.75: GPU cost per day"),
                                 ("Static plan", "z = 2", "gpu_cost_mean", "usd", "Static z = 2: GPU cost per day")]:
        put(ws, f"B{rr}", txt, "box")
        for j, (sc, _) in enumerate(DS):
            ref = STRESS_CELL.get((g, lab, sc, key))
            if not ref: continue
            v_ = next(float(q[key]) for q in v_str if q["scenario"] == sc and q["promise"].startswith("Joint") and q["group"] == g and q["label"] == lab)
            put(ws, f"{CL(3+j)}{rr}", f"=Sim_Results!{ref}", "bad" if (key == "p_meet_both" and v_ < 0.9) else "key", fm)
        rr += 1
    fz = next((q for q in v_fri if q["promise"].startswith("Daily") and q["group"] == "Adaptive plan"), None)
    note(ws, f"B{rr}", "Red = below the 90% promise; a buffer of z = 2.1 restores it, and only the adaptive plan can absorb a whole-day shift (Sim_Results).")
    if fz:
        note(ws, f"B{rr+1}", f"Real Friday: adaptive z = 1 served {100*float(fz['coverage']):.2f}% of the day but was {100*float(fz['worst']):.1f}% short at "
                             f"{int(float(fz['worst_hour_utc'])):02d}:00 UTC; every strictest-promise setting kept all hours within 5%.")
    rr += 3
r2 = rr
put(ws, f"B{r2}", "Supporting results (each from its own Solver model)", "sec")
sup = [("Core plan cost (Plan_MILP)", "=Plan_MILP!M36", "usd"), ("Saving vs fixed fleet (plan)", "=Plan_MILP!R13", "pct"),
       ("Optimal safety buffer, avg (Buffer_GRG)", "=Buffer_GRG!O6", "pct"),
       ("Cost of whole GPUs: integrality gap (LP_Shadow)", "=LP_Shadow!R19", "usd2"),
       ("Worst-hour coverage, 3% budget cut (MaxMin)", "=MaxMin!S8", "pct"),
       ("Worst-hour coverage, same budget, min total shortfall (best tied plan)", "=MaxMin!T8", "pct"),
       ("Best sourcing mix cost (Sourcing)", "=Sourcing!H12", "usd"), ("Saving from reserved + API mix", "=Sourcing!S7", "pct"),
       ("Mix saving vs fixed fleet on the same reserved contract", "=Sourcing!S12", "pct"),
       ("Best reactive rule: headroom h (Reactive_Evo)", "=Reactive_Evo!C11", "pct"),
       ("Faster start-up: cost per day to reach 15 min (Startup_CPM)", "=Startup_CPM!C29", "usd")]
for i, (lab, f, fmt) in enumerate(sup):
    rr = r2 + 1 + i
    put(ws, f"B{rr}", lab, "box"); put(ws, f"C{rr}", f, "key", fmt)
# charts on dashboard: copy of backtest chart & frontier
bt = wb["Backtest_Fri"]
ch = LineChart(); ch.title = "Friday May 17: demand vs capacity"; ch.height = 8.5; ch.width = 18
for col in [3, 8, 12, 14, 19]:
    ch.add_data(Reference(bt, min_col=col, min_row=F0, max_row=F1), titles_from_data=False)
for s, nm_, colr in zip(ch.series, names_, ["000000", "A6A6A6", "ED7D31", "5B9BD5", "C00000"]):
    s.tx = SeriesLabel(v=nm_); s.graphicalProperties.line.solidFill = colr
    s.graphicalProperties.line.width = 30000 if nm_ in ("Actual demand", "Adaptive plan") else 18000
ch.series[0].graphicalProperties.line.dashStyle = "sysDot"
ch.set_categories(Reference(bt, min_col=2, min_row=F0, max_row=F1)); ch.y_axis.title = "GPUs"; ch.x_axis.title = "Hour (UTC)"
ws.add_chart(ch, "H4")
if sim_frontier:
    sr = wb["Sim_Results"]
    sc = ScatterChart(); sc.title = "1,000 days: cost vs worst-hour risk"; sc.style = 13; sc.height = 8.5; sc.width = 18
    sc.x_axis.title = "GPU cost per day ($)"; sc.y_axis.title = "Worst hour, 90th pct"; sc.y_axis.numFmt = "0%"
    groups = {}
    for i, r_ in enumerate(sim_frontier):
        groups.setdefault(r_["group"], []).append(20 + i)
    for g, rws in groups.items():
        xs = Reference(sr, min_col=4, min_row=min(rws), max_row=max(rws)); ys = Reference(sr, min_col=6, min_row=min(rws), max_row=max(rws))
        s = Series(ys, xs, title=g); s.marker.symbol = "circle"; s.marker.size = 8
        s.marker.graphicalProperties.solidFill = colors.get(g, "000000"); s.marker.graphicalProperties.line.solidFill = colors.get(g, "000000")
        if len(rws) > 1: s.graphicalProperties.line.solidFill = colors.get(g, "000000")
        else: s.graphicalProperties.line.noFill = True
        sc.series.append(s)
    sc.x_axis.scaling.min = 3300; sc.y_axis.scaling.min = 0
    ws.add_chart(sc, "H22")

# order sheets
# ======================================================================== EXPORT_FOR_R
ws = sheet("Export_for_R", "Export_for_R - what R reads (live formulas; used by R/00_export_from_excel.R)",
           "Do not edit. After changing Inputs and re-solving, save the workbook and run R/00_export_from_excel.R to refresh data/model_inputs.csv and data/plan_from_excel.csv.",
           {"A": 16, "B": 14, "C": 3, "D": 8, "E": 12, "F": 12, "G": 12, "H": 12, "I": 13, "J": 10, "K": 10}, tab="7F7F7F")
header(ws, 4, 1, ["name", "value"], height=20)
for i_, nm_ in enumerate(PROW.keys()):
    put(ws, f"A{5+i_}", nm_, "box"); put(ws, f"B{5+i_}", f"={nm_}", "box", "0.0000")
header(ws, 4, 4, ["hour", "forecast", "sd_total", "sd_hour", "buffer", "demand_plan", "x", "y"], height=20)
for h in HOURS:
    rr = 5 + h
    for j_, f_ in enumerate([h, f"=Buffer_GRG!B{9+h}", f"=Buffer_GRG!C{9+h}", f"=Forecast!Y{8+h}", f"=Buffer_GRG!E{9+h}",
                             f"=Plan_MILP!B{12+h}", f"=Plan_MILP!D{12+h}", f"=Plan_MILP!C{12+h}"]):
        put(ws, f"{CL(4+j_)}{rr}", f_, "box", "0.0000" if j_ else None)

order = ["README", "Dashboard", "Inputs", "Data", "Forecast", "Buffer_GRG", "Plan_MILP", "LP_Shadow", "MaxMin", "Sourcing",
         "Reactive_Evo", "Backtest_Fri", "Sim_Results", "Sensitivity", "Startup_CPM", "Export_for_R"]
wb._sheets = [wb[n] for n in order]
wb.active = 1
for w_ in wb.worksheets:
    w_.sheet_view.zoomScale = 90
# --- final pass: show chart axes (openpyxl hides them by default in new Excel) and use explicit Calibri
#     instead of the theme font (which Chinese-locale Excel renders as SimSun)
from copy import copy as _copy
for _n in ("Plan_MILP", "MaxMin", "Sourcing"):
    wb[_n].column_dimensions["B"].width = 23  # room for the input labels in column A
for ws_ in wb.worksheets:
    for ch_ in getattr(ws_, "_charts", []):
        if ch_.title is not None and not isinstance(ch_.title, str):
            ch_.title.overlay = False
        if ch_.legend is not None:
            ch_.legend.position = "t"
        if hasattr(ch_, "varyColors"):
            ch_.varyColors = False
        for s_ in ch_.series:
            if hasattr(s_, "smooth"):
                s_.smooth = False
        for ax_ in (getattr(ch_, "x_axis", None), getattr(ch_, "y_axis", None)):
            if ax_ is not None:
                ax_.delete = False
                if ax_.title is not None and not isinstance(ax_.title, str):
                    ax_.title.overlay = False
    for row_ in ws_.iter_rows():
        for c_ in row_:
            if c_.value is not None and (c_.font is None or c_.font.scheme or not c_.font.name):
                f_ = _copy(c_.font) if c_.font is not None else Font()
                f_.scheme = None
                if not f_.name: f_.name = "Calibri"
                if not f_.sz: f_.sz = 11
                c_.font = f_
wb.save(OUT)
print("saved", OUT)
