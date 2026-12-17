"""Line-by-line Python port of R/03_simulation.R (Sining's model), used to
(1) reproduce the delivered R outputs exactly and (2) run the independent
validation. Column indices are kept 1-based (t = 1..54) to mirror the R code."""
import os
import numpy as np
import pandas as pd
from rrng import RRNG

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.environ.get("REPO", os.path.join(HERE, ".."))   # project root (this folder sits inside it)
OUT = os.path.join(HERE, "output")
os.makedirs(OUT, exist_ok=True)

inp = pd.read_csv(f"{REPO}/data/model_inputs.csv")
p = dict(zip(inp["name"], inp["value"].astype(float)))
pen = p["PenaltyShort"]
plan = pd.read_csv(f"{REPO}/data/plan_from_excel.csv")
pbb = pd.read_csv(f"{REPO}/data/plans_by_buffer.csv")
F24 = plan["forecast"].to_numpy()
sdh = plan["sd_hour"].to_numpy()
sdd = p["SdDay"]

hr = np.array(list(range(18, 24)) + list(range(24)) + list(range(24)))   # length 54
Fv = F24[hr]
day = np.array([1] * 6 + [2] * 24 + [3] * 24)
cols = np.arange(31, 55)            # 1-based measured day
C0 = cols - 1                        # 0-based


def run_policy(Dm, pol, planX=None, planY=None, lead=1, h=None, g=None, d=None, N=None, init=6):
    planX = plan["x"].to_numpy() if planX is None else np.asarray(planX, float)
    planY = plan["y"].to_numpy() if planY is None else np.asarray(planY, float)
    h = p["ReactH"] if h is None else h
    g = p["ReactG"] if g is None else g
    d = p["ReactD"] if d is None else d
    N = p["FixedN"] if N is None else N
    nS, nT = Dm.shape
    Cap, MaxS = p["ClusterCap"], p["MaxStarts"]
    x = np.zeros((nS, nT)); y = np.zeros((nS, nT))
    tgt = np.full((nS, nT + 3), np.nan)
    X = lambda t: x[:, t - 1]
    for t in range(init, nT + 1):
        hn = (hr[t - 1] + lead) % 24
        D1 = Dm[:, t - 2]; D2 = Dm[:, t - 3]
        tn = None; dd = None
        if pol == "Reactive":
            sig = D1 + (lead + 1) * g * (D1 - D2)
            tn = np.minimum(Cap, np.maximum(0, np.ceil((1 + h) * sig)))
            dd = d
        elif pol == "Adaptive plan":
            w = np.arange(max(1, t - int(p["AdaptWin"])), t)          # 1-based
            ratio = np.minimum(p["AdaptHi"], np.maximum(p["AdaptLo"], Dm[:, w - 1].sum(axis=1) / Fv[w - 1].sum()))
            tn = np.minimum(Cap, np.ceil(planX[hn] * ratio))
            dd = p["AdaptD"]
        if pol == "Fixed fleet":
            x[:, t - 1] = N; continue
        if pol == "Static plan":
            x[:, t - 1] = planX[hr[t - 1]]; y[:, t - 1] = planY[hr[t - 1]]; continue
        if t == init:
            x[:, t - 1] = np.minimum(Cap, np.ceil((1 + h) * D1)) if pol == "Reactive" else planX[hr[t - 1]]
        elif lead == 0:
            up = np.minimum(np.minimum(tn, x[:, t - 2] + MaxS), Cap)
            down = np.where(x[:, t - 2] > (1 + dd) * tn, tn, x[:, t - 2])
            x[:, t - 1] = np.where(tn >= x[:, t - 2], up, down)
            y[:, t - 1] = np.maximum(0, x[:, t - 1] - x[:, t - 2])
            continue
        else:
            avail = x[:, t - 2] + y[:, t - lead - 1]
            x[:, t - 1] = np.minimum(Cap, np.where(avail > (1 + dd) * tgt[:, t - 1], tgt[:, t - 1], avail))
        if t == init and lead >= 1:
            for k in range(1, lead + 1):
                tgt[:, t + k - 1] = tn
        tgt[:, t + lead - 1] = tn
        inflight = y[:, t - 2] if lead == 2 else 0
        y[:, t - 1] = np.maximum(0, np.minimum(np.minimum(MaxS, tn - x[:, t - 1] - inflight), Cap - x[:, t - 1] - inflight))
    return {"x": x, "y": y}


def metrics(Dm, r, init=6):
    x, y = r["x"], r["y"]
    short = np.maximum(Dm - x, 0)
    Dd = Dm[:, C0]; sh = short[:, C0]
    gpu_cost = p["PriceGPU"] * (x[:, C0].sum(1) + p["WarmUp"] * y[:, C0].sum(1))
    unserved = sh.sum(1)
    cov = 1 - unserved / Dd.sum(1)
    ratio = sh / Dd
    worst = ratio.max(1)
    h5 = (ratio > 0.05).sum(1)
    b = np.zeros(Dm.shape[0]); delay = np.zeros(Dm.shape[0])
    colset = set(cols.tolist())
    for j in range(init + 1, Dm.shape[1] + 1):
        b = np.maximum(0, b + Dm[:, j - 1] - x[:, j - 1])
        if j in colset:
            xj = x[:, j - 1]
            with np.errstate(divide="ignore", invalid="ignore"):
                dl = np.where(xj > 0, b / np.where(xj > 0, xj, 1) * 60, np.where(b > 1e-9, np.inf, 0))
            delay = np.maximum(delay, dl)
    return pd.DataFrame({"gpu_cost": gpu_cost, "penalized": gpu_cost + pen * unserved, "cov": cov,
                         "worst": worst, "h5": h5, "delay": delay})


def summ(m):
    ct, hc = p["CovTarget"], p["HourCap"]
    return {"gpu_cost_mean": m.gpu_cost.mean(), "gpu_cost_p90": np.quantile(m.gpu_cost, 0.9),
            "penalized_cost_mean": m.penalized.mean(), "coverage_mean": m["cov"].mean(),
            "p_meet_99": (m["cov"] >= ct - 1e-12).mean(), "worst_mean": m.worst.mean(),
            "worst_p90": np.quantile(m.worst, 0.9), "hours_over5_mean": m.h5.mean(),
            "delay_p90": np.quantile(m.delay, 0.9),
            "p_meet_both": ((m["cov"] >= ct - 1e-12) & (m.worst <= hc + 1e-12)).mean()}


def make_paths(S=1000, scale_err=1.0, surge_p=0.0, shift=0.0, seed=809, err="iid"):
    """err='iid' reproduces R exactly. Other error structures are used only in
    the independent model-risk checks (not in the R code)."""
    rng = RRNG(seed)
    shock = rng.rnorm(S * 3, 0, sdd * scale_err).reshape(3, S).T          # column-major fill
    z = rng.rnorm(S * 54, 0, 1).reshape(54, S).T
    if err == "ar1":         # same marginal s.d., hour-to-hour correlation 0.6
        rho = 0.6
        e = np.empty_like(z); e[:, 0] = z[:, 0]
        for j in range(1, 54):
            e[:, j] = rho * e[:, j - 1] + np.sqrt(1 - rho ** 2) * z[:, j]
        z = e
    elif err == "t5":        # heavy tails, same s.d.: t(5) scaled by sqrt(3/5)
        rng2 = np.random.default_rng(seed + 1)
        tdraw = rng2.standard_t(5, size=z.shape) * np.sqrt(3 / 5)
        z = tdraw
    noise = z * (sdh[hr] * scale_err)[None, :]
    Dm = Fv[None, :] * (1 + shock[:, day - 1] + noise)
    if shift != 0:
        Dm[:, C0] = Dm[:, C0] * (1 + shift)
    if surge_p > 0:
        hit = rng.rbinom1(S, surge_p) == 1
        start = rng.sample_replace(list(range(22)), S)
        for s in np.where(hit)[0]:
            j = 30 + start[s] + np.arange(1, 4)        # 1-based
            Dm[s, j - 1] = Dm[s, j - 1] * 1.3
    return np.maximum(Dm, 0)


def plan_z(z):
    pz = pbb[np.abs(pbb.z - z) < 1e-9].sort_values("hour")
    return pz["x"].to_numpy(), pz["y"].to_numpy(), pz


def run_setting(Dm, group, knob):
    if group in ("Adaptive plan", "Static plan"):
        X, Y, _ = plan_z(knob)
        return run_policy(Dm, group, planX=X, planY=Y)
    if group == "Fixed fleet":
        return run_policy(Dm, group, N=knob)
    if group == "Reactive":
        return run_policy(Dm, group, h=knob)
    if group == "Base Adaptive (GRG buffer)":
        return run_policy(Dm, "Adaptive plan")
    if group == "Base Static (GRG buffer)":
        return run_policy(Dm, "Static plan")
    raise ValueError(group)


def real_friday_matrix():
    hc = pd.read_csv(f"{REPO}/data/hourly_conv.csv")
    hc["gpu"] = p["Scale"] * (hc.input_tokens / p["PrefillTPS"] + hc.output_tokens / p["DecodeTPS"]) / 3600 / p["Util"]
    idx = list(hc.index[(hc.date == "2024-05-15") & (hc.hour >= 18)]) + list(hc.index[hc.date == "2024-05-16"]) + \
        list(hc.index[hc.date == "2024-05-17"])
    return hc.gpu.to_numpy()[idx][None, :], hc
