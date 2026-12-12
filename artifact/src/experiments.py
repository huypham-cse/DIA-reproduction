"""`make all` step 1 (revision 2): derive the configuration from cached REAL traces (isolated traces, chunked
re-measurement, in-situ dispatcher calibration), run the trace-driven simulation campaign, the repeated-split
and coverage studies, the live-campaign analysis and sim-vs-live fidelity, and write results/*.csv + summary.json."""
import json, os, sys, math, random, statistics as st, csv, re, glob
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stats, analysis
from sim import Item, simulate, finish_bound

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TR = os.path.join(ROOT, "results/traces"); LV = os.path.join(TR, "live2"); RES = os.path.join(ROOT, "results")
BASE = json.load(open(os.path.join(ROOT, "src/base_config.json")))
SEEDS = list(range(BASE["n_seeds"])); HORIZON = BASE["horizon_s"]
MAIN = ["edf_inline", "mean_budget", "hfb", "fast_only", "fifo1", "idk_wc", "idk_wc_bg", "dia", "hfb_safe"]
REF = "hfb_safe"  # the proposed default design (hard-first + background chunks + overrun safe mode)
ABL = ["dia", "dia_r", "dia_noadmit", "dia_nobg", "dia_nodrift", "dia_oneshot", "dia_nosafe", "hfb", "hfb_safe"]
ALLP = sorted(set(MAIN + ABL))
SCEN = ["iid", "burst", "hardburst", "markov", "drift", "promptdrift", "overload", "tenant", "stress", "inject", "labelonly"]
NAMES = {"fifo1": "FIFO (no isolation)", "edf_inline": "AccIDK-EDF", "mean_budget": "Mean-budget", "idk_wc": "IDK-WC",
         "idk_wc_bg": "IDK-WC+BG", "fast_only": "Fast-only", "hfb": "Hard-first BG", "dia": "DIA+G", "hfb_safe": "DIA (proposed)",
         "dia_noadmit": "DIA w/o admission", "dia_nobg": "DIA w/o background lane", "dia_nodrift": "DIA w/o drift monitor",
         "dia_oneshot": "DIA w/o chunking", "dia_nosafe": "DIA w/o overrun safe mode", "dia_r": "DIA-R (reservation serves BG)"}
LIVEMAP = {"fifo": "fifo1", "edf": "edf_inline", "mean": "mean_budget", "hfb": "hfb", "dia": "dia", "dia_nosafe": "dia_nosafe", "hfb_safe": "hfb_safe"}
EX_MED = [0.0, 0.0]  # median in-situ brake / fast execution (set in main), used by the reservation-free forecast


def jl(path):
    return [json.loads(l) for l in open(path)]


from stats import empirical_quantile as q



def wcsv(name, rows, cols=None):
    cols = cols or list(rows[0].keys())
    with open(os.path.join(RES, name), "w", newline="") as f:
        w = csv.writer(f); w.writerow(cols)
        for r in rows:
            w.writerow([round(r.get(c, ""), 6) if isinstance(r.get(c, ""), float) else r.get(c, "") for c in cols])


# ------------------------------------------------------------------ data
def load_items():
    fast = {r["id"]: r for r in jl(os.path.join(TR, "fast_qwen2.5_3b-instruct.jsonl"))}
    one = {r["id"]: r for r in jl(os.path.join(TR, "large_qwen2.5_14b.jsonl"))}
    ch = {r["id"]: r for r in jl(os.path.join(LV, "chunked_all.jsonl"))} if os.path.exists(os.path.join(LV, "chunked_all.jsonl")) else {}
    lo = {r["id"]: r for r in jl(os.path.join(LV, "labelonly.jsonl"))} if os.path.exists(os.path.join(LV, "labelonly.jsonl")) else {}
    items = {}
    for i, f in fast.items():
        c = ch.get(i); o = one[i]; l = lo.get(i)
        items[i] = Item(id=i, label=f["label"], fpred=f["pred"], conf=f.get("conf", 0.0),
                        N=c["N"] if c else o["gen_tokens"] // BASE["chunk"] + 1, lpred=c["pred"] if c else o["pred"],
                        lconf=c.get("conf") if c else None, lo_N=1, lo_pred=l["pred"] if l else o["pred"],
                        lo_conf=l.get("conf") if l else None)
    return items, bool(ch), bool(lo)


class Exec:
    """Execution-time sampler. In-situ distributions (segments measured inside the live dispatcher during the
    calibration runs) when available; isolated traces otherwise."""
    def __init__(self, brake, fast, chunk0, chunk1, oneshot):
        self.b, self.f, self.c0, self.c1, self.o = brake, fast, chunk0, chunk1, oneshot

    def brake(self, rng): return rng.choice(self.b)
    def fast(self, rng): return rng.choice(self.f)
    def chunk(self, rng, pos): return rng.choice(self.c0 if pos == 0 else self.c1)
    def oneshot(self, rng): return rng.choice(self.o)


def segs_of(paths):
    out = []
    for p in paths:
        out += [e for e in jl(p) if e.get("e") == "seg"]
    return out


def insitu_exec():
    paths = sorted(glob.glob(os.path.join(LV, "run_calib_*.jsonl")))
    if not paths:
        return None, None
    s = segs_of(paths)
    ex = Exec([e["dur"] for e in s if e["kind"] == "brake"], [e["dur"] for e in s if e["kind"] == "fast"],
              [e["dur"] for e in s if e["kind"] == "chunk" and e.get("pos") == 0] or [e["dur"] for e in s if e["kind"] == "chunk"],
              [e["dur"] for e in s if e["kind"] == "chunk" and e.get("pos", 1) > 0],
              [e["dur"] for e in s if e["kind"] == "oneshot"])
    return ex, s


def run_exec(segs, pooled):
    """Sampler built from one live run's OWN segment durations (A15 diagnostic, not a fidelity test: it uses the data
    it is compared with). Kinds the run never executed fall back to the pooled calibration lists; the run's policy
    never samples them."""
    pick = lambda kind, pos=None: [e["dur"] for e in segs if e["kind"] == kind and (pos is None or pos(e.get("pos", 1)))]
    return Exec(pick("brake") or pooled.b, pick("fast") or pooled.f, pick("chunk", lambda q: q == 0) or pooled.c0,
                pick("chunk", lambda q: q > 0) or pooled.c1, pick("oneshot") or pooled.o)


def calib_medians():
    """Median segment durations of each calibration run: the interleaving of a policy changes hard-segment times."""
    out = {}
    for name in ("dia", "edf", "fifo"):
        s = segs_of([os.path.join(LV, f"run_calib_{name}.jsonl")])
        out[name] = {k: st.median(e["dur"] for e in s if e["kind"] == k) for k in ("brake", "fast")}
    return out


def derive_config(items, split_seed, ex_meta):
    cfg = dict(BASE)
    sz = json.load(open(os.path.join(LV, "sizing.json"))) if os.path.exists(os.path.join(LV, "sizing.json")) else None
    if sz:
        for k in ("T_I", "brake_period", "brake_deadline", "fast_deadline", "decision_deadline", "Q", "P", "C_brake", "C_fast", "qbar", "chunk_med"):
            cfg[k] = sz["cfg"][k]
    else:
        cfg.update(C_brake=0.055, C_fast=0.223, qbar=0.629, chunk_med=0.30)
    ids = sorted(items); rng = random.Random(split_seed); rng.shuffle(ids); n = len(ids)
    calA, calB, test = ids[: n // 6], ids[n // 6: n // 3], ids[n // 3:]
    theta = 1.0
    for t in sorted({items[i].conf for i in calA}):
        acc = [items[i] for i in calA if items[i].conf >= t]
        if acc and sum(x.fpred == x.label for x in acc) / len(acc) >= BASE["precision_target"]:
            theta = t; break
    cfg["theta"] = theta
    escA = [i for i in calA if items[i].conf < theta]; escB = [i for i in calB if items[i].conf < theta]
    cfg["p_hat"] = len(escA) / len(calA)
    cnts = sorted(items[i].N for i in escA)
    r = stats.tolerance_rank(len(cnts), BASE["allow_beta"], BASE["delta"] / 2)
    cfg["allow_chunks"] = cnts[r - 1] if r else cnts[-1]; cfg["allow_chunks_wc"] = cnts[-1]
    # large-model abstention threshold (same precision target as the fast tier), on calA escalations
    lc = [(items[i].lconf, items[i].lpred == items[i].label) for i in escA if items[i].lconf is not None]
    cfg["theta_large"] = 0.0
    for t in sorted({c for c, _ in lc}):
        acc = [ok for c, ok in lc if c >= t]
        if acc and sum(acc) / len(acc) >= BASE["precision_target"]:
            cfg["theta_large"] = t; break
    k = cfg["allow_chunks"]
    x = sum(1 for i in escB if items[i].N <= k and items[i].lpred == items[i].label)
    cfg["T2_n"], cfg["T2_x"], cfg["T2_lower"] = len(escB), x, stats.cp_lower(x, len(escB), BASE["delta"] / 2)
    cfg["cusum_p0"] = 1 - BASE["allow_beta"]; cfg["cusum_p1"] = min(0.9, 3 * cfg["cusum_p0"])
    tasks = [(cfg["C_brake"], cfg["brake_period"], cfg["brake_deadline"]), (cfg["C_fast"], cfg["T_I"], cfg["fast_deadline"])]
    ok, slack, _ = analysis.hard_test(tasks, cfg["Q"], cfg["P"], cfg["qbar"])
    cfg["T1_ok"], cfg["T1_slack"], cfg["Us"] = ok, slack, cfg["Q"] / cfg["P"]
    cfg["U_hard_med"] = EX_MED[0] / cfg["brake_period"] + EX_MED[1] / cfg["T_I"]
    # allowance under the label-only prompt (for the real prompt-drift scenario)
    cfg["allow_lo"] = 1
    return cfg, calA, calB, test


def scen_knobs(scn, cfg):
    if scn == "tenant":
        return {"tenant": (BASE["tenant_C"], BASE["tenant_T"]), "tenant_seg": min(0.9 * cfg["qbar"], BASE["tenant_seg"])}
    if scn == "stress":
        H = HORIZON
        return {"inflate": [(t, t + BASE["stress_len"], BASE["stress_factor"]) for t in range(100, int(H), int(BASE["stress_every"]))],
                "reprefill": BASE["stress_reprefill"]}
    if scn in ("promptdrift", "labelonly"):
        return {"allow_override": None, "win_start": HORIZON / 2}
    if scn == "inject":
        return {"inflate_chunk": [(t, t + BASE["inject_len"], BASE["inject_factor"]) for t in range(100, int(HORIZON), int(BASE["stress_every"]))]}
    return {}


def make_stream(scn, items, test, cfg, seed, horizon, burst_len=None):
    rng = random.Random(1000 * seed + sum(map(ord, scn)))
    U = [i for i in test if items[i].conf < cfg["theta"]]; C = [i for i in test if items[i].conf >= cfg["theta"]]
    Nq = q([items[i].N for i in U], 0.75)
    HARD = [i for i in U if items[i].N >= Nq or items[i].lpred != items[i].label] or U
    out, t, regime = [], 0.0, 0
    bl = burst_len if burst_len is not None else BASE["burst_len"]
    while t < horizon:
        scale, lo = 1.0, False
        in_burst = (t % BASE["burst_every"]) < bl * cfg["T_I"] * 1.1
        if scn in ("iid", "tenant", "stress", "inject"):
            i = rng.choice(test)
        elif scn == "burst":
            i = rng.choice(U) if in_burst else rng.choice(test)
        elif scn == "hardburst":
            i = rng.choice(HARD) if in_burst else rng.choice(test)
        elif scn == "markov":
            if rng.random() < BASE["markov_switch"]: regime = 1 - regime
            i = rng.choice(U) if rng.random() < (0.85 if regime else 0.15) else rng.choice(C)
        elif scn == "drift":
            pu = cfg["p_hat"] + (0.8 - cfg["p_hat"]) * t / horizon
            i = rng.choice(U) if rng.random() < pu else rng.choice(C)
            scale = 1.0 if t < horizon / 2 else BASE["drift_chunk_scale"]
        elif scn == "promptdrift":
            i = rng.choice(test); lo = t < horizon / 2
        elif scn == "labelonly":
            i = rng.choice(test); lo = True
        elif scn == "overload":
            i = rng.choice(U)
        out.append((t, items[i], scale, lo))
        t += cfg["T_I"] * (1 + rng.random() * BASE["jitter"])
    return out


def run(pol, scn, items, test, cfg, ex, seed, horizon=None, burst_len=None):
    horizon = horizon or HORIZON
    kn = scen_knobs(scn, cfg)
    if scn in ("promptdrift", "labelonly"):
        kn["allow_override"] = cfg["allow_lo"]
    return simulate(pol, make_stream(scn, items, test, cfg, seed, horizon, burst_len), cfg, ex, random.Random(seed * 7919 + 11), horizon, kn)


def boot_diff(a, b, seed=3):
    d = [x - y for x, y in zip(a, b)]; lo, hi = stats.bootstrap_ci(d, seed=seed)
    return sum(d) / len(d), lo, hi


# ------------------------------------------------------------------ main
def main():
    items, have_chunked, have_lo = load_items()
    ex, cal_segs = insitu_exec()
    if ex is None:  # development fallback: isolated traces
        ch = jl(os.path.join(TR, "chunked.jsonl")); ch = [r for r in ch if r["chunk"] == BASE["chunk"]]
        ex = Exec([0.05], [r["wall_s"] for r in jl(os.path.join(TR, "fast_qwen2.5_3b-instruct.jsonl"))],
                  [r["chunks"][0] for r in ch], [d for r in ch for d in r["chunks"][1:]], [r["wall_s"] for r in jl(os.path.join(TR, "large_qwen2.5_14b.jsonl"))])
    EX_MED[0], EX_MED[1] = st.median(ex.b), st.median(ex.f)
    cfg, calA, calB, test = derive_config(items, BASE["split_seed"], None)
    summary = {"note": "Per-item confidence/labels/chunk counts and all execution-time distributions are REAL measurements "
               "(in-situ = measured inside the live dispatcher). Multi-job results are a trace-driven SIMULATION except the "
               "live campaign (live2/run_camp_*, run_inj_*).", "have_chunked": have_chunked, "have_labelonly": have_lo,
               "config": {k: v for k, v in cfg.items() if not isinstance(v, (list, dict))}}
    if cal_segs:
        summary["calib_regime_medians"] = calib_medians()
        summary["calib_pooled_mean"] = {"brake": st.mean(ex.b), "fast": st.mean(ex.f)}
    # ---------------- trace statistics (isolated) + in-situ bounds
    trows = []
    for m, kind in [("qwen2.5_0.5b-instruct", "fast"), ("qwen2.5_3b-instruct", "fast"), ("qwen2.5_7b", "large"), ("qwen2.5_14b", "large")]:
        rs = jl(os.path.join(TR, f"{kind}_{m}.jsonl")); w = [r["wall_s"] for r in rs]
        cold = [r for r in jl(os.path.join(TR, "cold.jsonl")) if r["model"].replace(":", "_") == m and r["cold"]]
        trows.append({"model": m.replace("_", ":"), "role": kind, "n": len(rs), "acc": sum(r["pred"] == r["label"] for r in rs) / len(rs),
                      "invalid": sum(r["pred"] == "invalid" for r in rs) / len(rs), "med": q(w, .5), "p99": q(w, .99), "max": max(w),
                      "cold_med": q([c["wall_s"] for c in cold], .5)})
    wcsv("trace_stats.csv", trows)
    unc_all = [i for i in items if items[i].conf < cfg["theta"]]
    summary["escalated_stats"] = {"n": len(unc_all), "large_acc": sum(items[i].lpred == items[i].label for i in unc_all) / len(unc_all),
                                  "fast_acc": sum(items[i].fpred == items[i].label for i in unc_all) / len(unc_all),
                                  "lo_acc": sum(items[i].lo_pred == items[i].label for i in unc_all) / len(unc_all),
                                  "N_med": q([items[i].N for i in unc_all], .5), "N_max": max(items[i].N for i in unc_all)}
    if have_chunked:
        chk = {r["id"]: r for r in jl(os.path.join(LV, "chunked_all.jsonl"))}; one = {r["id"]: r for r in jl(os.path.join(TR, "large_qwen2.5_14b.jsonl"))}
        summary["chunk_vs_oneshot"] = {"label_agree": sum(chk[i]["pred"] == one[i]["pred"] for i in chk) / len(chk),
                                       "N_equal_formula": sum(chk[i]["N"] == one[i]["gen_tokens"] // BASE["chunk"] + 1 for i in chk) / len(chk), "n": len(chk)}
    if have_lo:
        lo = jl(os.path.join(LV, "labelonly.jsonl"))
        summary["labelonly"] = {"n": len(lo), "acc": sum(r["pred"] == r["label"] for r in lo) / len(lo), "med": q([r["wall_s"] for r in lo], .5),
                                "max": max(r["wall_s"] for r in lo)}
    brows = []
    if cal_segs:
        for kind in ("brake", "fast", "chunk", "oneshot"):
            for prev in sorted({str(e.get("prev")) for e in cal_segs if e["kind"] == kind}):
                d = [e["dur"] for e in cal_segs if e["kind"] == kind and str(e.get("prev")) == prev]
                if d:
                    brows.append({"kind": kind, "prev": prev, "n": len(d), "med": q(d, .5), "p99": q(d, .99), "max": max(d)})
        wcsv("insitu_transitions.csv", brows)
        sz = json.load(open(os.path.join(LV, "sizing.json")))
        summary["sizing"] = {k: v for k, v in sz.items() if k != "cfg"}
    # ---------------- interference / chunking (isolated, round 1)
    inter = jl(os.path.join(TR, "interference.jsonl"))
    irows = []
    for name, sel in (("fast alone", None), ("fast with concurrent 14B", "fast_under_large")):
        ws = [r["wall_s"] for r in inter if r.get("phase") == sel] if sel else [r["wall_s"] for r in jl(os.path.join(TR, "fast_qwen2.5_3b-instruct.jsonl"))][:200]
        irows.append({"setting": name, "n": len(ws), "med": q(ws, .5), "p99": q(ws, .99), "max": max(ws)})
    wcsv("interference.csv", irows)
    crow = []
    one = {r["id"]: r for r in jl(os.path.join(TR, "large_qwen2.5_14b.jsonl"))}
    for kk in (4, 8, 16):
        rs = [r for r in jl(os.path.join(TR, "chunked.jsonl")) if r["chunk"] == kk]; d = [x for r in rs for x in r["chunks"]]
        crow.append({"chunk": kk, "n": len(rs), "dur_med": q(d, .5), "dur_max": max(d), "overhead": st.mean(r["wall_s"] / one[r["id"]]["wall_s"] for r in rs),
                     "agree": sum(r["pred"] == one[r["id"]]["pred"] for r in rs) / len(rs)})
    wcsv("chunking.csv", crow)
    # ---------------- main campaign
    raw = []
    for scn in SCEN:
        for pol in ALLP:
            for s in SEEDS:
                o = run(pol, scn, items, test, cfg, ex, s)
                raw.append({"scenario": scn, "policy": pol, "seed": s, **o})
    cols = [c for c in raw[0].keys()]
    wcsv("sim_raw.csv", raw, cols)
    by = {}
    for r in raw:
        by.setdefault((r["scenario"], r["policy"]), []).append(r)
    main_rows = []
    for scn in SCEN:
        ref = sorted(by[(scn, REF)], key=lambda r: r["seed"]); refu = [r["useful_correct"] / r["jobs"] for r in ref]
        fam = [p for p in MAIN if p != REF]
        # drop exact duplicates of another member from the test family
        sig = {}
        for p in fam:
            key = tuple(r["useful_correct"] for r in sorted(by[(scn, p)], key=lambda r: r["seed"]))
            sig.setdefault(key, []).append(p)
        fam = [v[0] for v in sig.values()]
        pv = {}
        for pol in ALLP:
            rs = sorted(by[(scn, pol)], key=lambda r: r["seed"]); u = [r["useful_correct"] / r["jobs"] for r in rs]
            m, lo, hi = sum(u) / len(u), *stats.bootstrap_ci(u, seed=7)
            dm, dlo, dhi = boot_diff(u, refu)
            p = stats.wilcoxon_exact([r["useful_correct"] for r in ref], [r["useful_correct"] for r in rs]) if pol in fam else None
            pv[pol] = p
            lc = sum(r["large_commits"] for r in rs)
            main_rows.append({"scenario": scn, "policy": pol, "name": NAMES[pol], "useful": m, "useful_lo": lo, "useful_hi": hi,
                              "d_vs_dia": dm, "d_lo": dlo, "d_hi": dhi,
                              "fallback": st.mean(r["fallback"] / r["jobs"] for r in rs), "wrong": st.mean(r["wrong_commit"] / r["jobs"] for r in rs),
                              "wrong_large": (sum(r["large_wrong"] for r in rs) / lc) if lc else 0.0,
                              "abst_useful": st.mean(r["abst_useful"] / r["jobs"] for r in rs), "abst_wrong": st.mean(r["abst_wrong"] / r["jobs"] for r in rs),
                              "hard_miss": sum(r["hard_miss"] for r in rs), "miss_seeds": sum(1 for r in rs if r["hard_miss"] > 0),
                              "overruns": sum(r["overruns"] for r in rs), "safe_entries": sum(r["safe_entries"] for r in rs),
                              "util": st.mean(r["util"] for r in rs), "ontime_guar": sum(r["ontime_guar"] for r in rs), "ontime_bg": sum(r["ontime_bg"] for r in rs),
                              "correct_guar": sum(r["correct_guar"] for r in rs), "correct_bg": sum(r["correct_bg"] for r in rs),
                              "admitted": sum(r["admitted"] for r in rs), "admitted_ok_correct": sum(r["admitted_ok_correct"] for r in rs),
                              "tenant_miss": sum(r["tenant_miss"] for r in rs), "tenant_jobs": sum(r["tenant_jobs"] for r in rs),
                              "tenant_done": st.mean(r["tenant_done"] for r in rs),
                              "p99_brake": max(r["p99_resp_brake"] for r in rs), "max_brake": max(r["max_resp_brake"] for r in rs),
                              "p99_fast": max(r["p99_resp_fast"] for r in rs), "max_fast": max(r["max_resp_fast"] for r in rs),
                              "promised": sum(r["promised"] for r in rs), "promise_kept": sum(r["promise_kept"] for r in rs),
                              "promise_kept_correct": sum(r["promise_kept_correct"] for r in rs), "escalated": sum(r["escalated"] for r in rs),
                              "unpromised_wait": sum(r["unpromised_wait"] for r in rs) / max(1, sum(r["escalated"] for r in rs)),
                              "charged_wait": sum(r["charged_wait"] for r in rs) / max(1, sum(r["escalated"] for r in rs)),
                              "nopromise_wait": sum(r["nopromise_wait"] for r in rs) / max(1, sum(r["escalated"] for r in rs)),
                              "fc_charged_wait": sum(r["fc_charged_wait"] for r in rs) / max(1, sum(r["escalated"] for r in rs)),
                              "forecast": sum(r["forecast"] for r in rs), "fc_kept": sum(r["fc_kept"] for r in rs), "fc_kept_correct": sum(r["fc_kept_correct"] for r in rs),
                              "safe_duty": st.mean(r["safe_duty"] for r in rs),
                              "win_adm": sum(r["win_adm"] for r in rs), "win_kept": sum(r["win_kept"] for r in rs), "win_kept_correct": sum(r["win_kept_correct"] for r in rs),
                              "p": p if p is not None else 1.0, "in_family": int(pol in fam)})
        ps = [pv[p] for p in fam]; adj = stats.holm(ps)
        for r in main_rows:
            if r["scenario"] == scn:
                r["p_holm"] = adj[fam.index(r["policy"])] if r["policy"] in fam else 1.0
    wcsv("sim_main.csv", main_rows)
    # utility sweep (useful - w*wrong), with and without large-model abstention
    urows = []
    for r in main_rows:
        rs = sorted(by[(r["scenario"], r["policy"])], key=lambda x: x["seed"])
        for w in (1, 2, 5, 10):
            us = [(x["useful_correct"] - w * x["wrong_commit"]) / x["jobs"] for x in rs]; lo, hi = stats.bootstrap_ci(us, seed=11)
            urows.append({"scenario": r["scenario"], "policy": r["policy"], "w": w, "utility": r["useful"] - w * r["wrong"], "u_lo": lo, "u_hi": hi,
                          "utility_abst": r["abst_useful"] - w * r["abst_wrong"]})
    wcsv("utility.csv", urows)
    # ---------------- burst sweep
    brow = []
    for bl in (0, 5, 10, 20, 30, 40):
        for pol in ("fifo1", "edf_inline", "mean_budget", "hfb", "dia"):
            ms = [run(pol, "burst", items, test, cfg, ex, s, burst_len=bl)["hard_miss"] for s in SEEDS[:5]]
            brow.append({"burst": bl, "policy": pol, "misses": st.mean(ms)})
    wcsv("burst_sweep.csv", brow)
    # ---------------- stress-intensity sweep (A1/A2 violations of growing severity)
    srow = []
    for fct in (1.0, 1.5, 2.0, 3.0, 4.0):
        for pol in ("fifo1", "edf_inline", "mean_budget", "hfb", "hfb_safe", "dia_nosafe", "dia"):
            ms = []
            for s_ in SEEDS[:5]:
                kn = {"inflate": [(t, t + BASE["stress_len"], fct) for t in range(100, int(HORIZON), int(BASE["stress_every"]))], "reprefill": BASE["stress_reprefill"] if fct > 1 else 0.0}
                ms.append(simulate(pol, make_stream("iid", items, test, cfg, s_, HORIZON), cfg, ex, random.Random(s_ * 7919 + 11), HORIZON, kn)["hard_miss"])
            srow.append({"factor": fct, "policy": pol, "misses": st.mean(ms)})
    wcsv("stress_sweep.csv", srow)
    hrow = []
    for hold in (5.0, 10.0, 20.0, 40.0):
        c2 = dict(cfg); c2["safe_hold"] = hold
        for scn in ("stress", "iid"):
            rs = [run("hfb_safe", scn, items, test, c2, ex, s_) for s_ in SEEDS[:5]]
            hrow.append({"hold": hold, "scenario": scn, "misses": sum(r["hard_miss"] for r in rs), "useful": st.mean(r["useful_correct"] / r["jobs"] for r in rs),
                         "duty": st.mean(r["safe_duty"] for r in rs)})
    wcsv("tsafe_sweep.csv", hrow)
    # ---------------- Q/P sweep
    tasks = [(cfg["C_brake"], cfg["brake_period"], cfg["brake_deadline"]), (cfg["C_fast"], cfg["T_I"], cfg["fast_deadline"])]
    qrows = []
    for mq in (1, 2, 3):
        Qv = round(mq * cfg["qbar"] + 0.005, 3)
        for us in (0.10, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.5):
            Pv = round(Qv / us, 3); c2 = dict(cfg); c2.update(Q=Qv, P=Pv)
            ok, slack, _ = analysis.hard_test(tasks, Qv, Pv, cfg["qbar"])
            for scn in ("iid", "tenant", "overload"):
                rs = [run("dia", scn, items, test, c2, ex, s) for s in SEEDS[:5]]
                qrows.append({"m": mq, "Q": Qv, "P": Pv, "Us": round(Qv / Pv, 3), "T1_ok": int(ok), "scenario": scn,
                              "useful": st.mean(r["useful_correct"] / r["jobs"] for r in rs), "misses": sum(r["hard_miss"] for r in rs),
                              "tenant_miss": st.mean(r["tenant_miss"] for r in rs), "tenant_done": st.mean(r["tenant_done"] for r in rs),
                              "guar_share": sum(r["ontime_guar"] for r in rs) / max(1, sum(r["esc_ontime"] for r in rs))})
    wcsv("qp_sweep.csv", qrows)
    feasT = [r for r in qrows if r["T1_ok"] and r["scenario"] == "tenant"]
    bt = max(feasT, key=lambda r: r["useful"])
    c2 = dict(cfg); c2.update(Q=bt["Q"], P=bt["P"])
    best = {}
    for pol, cc in (("dia", c2), ("dia_r", c2), ("hfb", cfg), ("hfb_safe", cfg)):
        rs = [run(pol, "tenant", items, test, cc, ex, s_) for s_ in SEEDS]
        u = [r["useful_correct"] / r["jobs"] for r in rs]; lo, hi = stats.bootstrap_ci(u, seed=5)
        tm = [r["tenant_miss"] / max(1, r["tenant_jobs"]) for r in rs]; tlo, thi = stats.bootstrap_ci(tm, seed=5)
        best[pol] = {"useful": st.mean(u), "lo": lo, "hi": hi, "tenant_miss_rate": st.mean(tm), "t_lo": tlo, "t_hi": thi,
                     "tenant_done": st.mean(r["tenant_done"] for r in rs), "misses": sum(r["hard_miss"] for r in rs)}
    summary["qp_best"] = {"m": bt["m"], "Us": bt["Us"], "Q": bt["Q"], "P": bt["P"], "policies": best}
    # ---------------- admissible-timing region with and without the server (Theorem 1 with in-situ bounds)
    def min_db(T_I, server):
        for DB10 in range(5, 200):
            DB = DB10 / 10
            tasks2 = [(cfg["C_brake"], DB, DB), (cfg["C_fast"], T_I, cfg["fast_deadline"])]
            if server is None:
                ok, _, _ = analysis.hard_test_noserver(tasks2, cfg["qbar"])
            else:
                mq, us = server; Qv = round(mq * cfg["qbar"] + 0.005, 3)
                ok, _, _ = analysis.hard_test(tasks2, Qv, Qv / us, cfg["qbar"])
            if ok:
                return DB
        return None
    rgrows = []
    for T_I in (0.5, 0.75, 1.0, 1.5, 2.0):
        row = {"T_I": T_I, "none": min_db(T_I, None)}
        for mq, us in ((1, 0.2), (1, 0.35), (1, 0.5), (2, 0.35), (2, 0.5)):
            row[f"m{mq}_u{int(us * 100)}"] = min_db(T_I, (mq, us))
        rgrows.append(row)
    wcsv("timing_region.csv", [{k: (v if v is not None else "") for k, v in r.items()} for r in rgrows])
    # band between the Corollary-2 threshold bounds (0.46 for R_F >= 0, 0.49 for R_F >= C_F): lanes that may or may not promise
    bandrows = []
    for T_I in (1.0, 1.5, 2.0):
        row = {"T_I": T_I}
        for us in (0.46, 0.47, 0.48, 0.49, 0.50):
            for mq in (1, 2):
                row[f"m{mq}_u{int(round(us * 100))}"] = min_db(T_I, (mq, us))
        bandrows.append(row)
    wcsv("timing_region_band.csv", [{k: (v if v is not None else "") for k, v in r.items()} for r in bandrows])
    # scale needed for robot-realistic brake deadlines (all bounds and periods scaled by s; region is linear)
    db_ref = next(r["none"] for r in rgrows if r["T_I"] == 0.75)
    summary["robot_scaling"] = [{"D_B": d, "scale": d / db_ref, "qbar": cfg["qbar"] * d / db_ref, "C_F": cfg["C_fast"] * d / db_ref,
                                 "C_B": cfg["C_brake"] * d / db_ref} for d in (0.1, 0.2, 0.5)]
    summary["region_ref"] = {"T_I": 0.75, "D_B_noserver": db_ref}
    # ---------------- tight configuration admissible without the server but not with it
    tight = dict(cfg); tight.update(T_I=0.75, brake_period=db_ref, brake_deadline=db_ref)
    okS, _, _ = analysis.hard_test([(cfg["C_brake"], db_ref, db_ref), (cfg["C_fast"], 0.75, cfg["fast_deadline"])], cfg["Q"], cfg["P"], cfg["qbar"])
    okN, _, _ = analysis.hard_test_noserver([(cfg["C_brake"], db_ref, db_ref), (cfg["C_fast"], 0.75, cfg["fast_deadline"])], cfg["qbar"])
    trows = []
    for scn in ("iid", "burst", "overload", "stress"):
        for pol in ("fifo1", "edf_inline", "mean_budget", "fast_only", "hfb", "hfb_safe", "dia"):
            rs = [run(pol, scn, items, test, tight, ex, s_) for s_ in SEEDS]
            u = [r["useful_correct"] / r["jobs"] for r in rs]; lo, hi = stats.bootstrap_ci(u, seed=3)
            trows.append({"scenario": scn, "policy": pol, "useful": st.mean(u), "lo": lo, "hi": hi, "misses": sum(r["hard_miss"] for r in rs),
                          "bound_util": cfg["C_brake"] / tight["brake_period"] + cfg["C_fast"] / tight["T_I"] + (cfg["Q"] / cfg["P"] if pol.startswith("dia") else 0.0),
                          "wrong": st.mean(r["wrong_commit"] / r["jobs"] for r in rs)})
    wcsv("tight_config.csv", trows)
    summary["tight"] = {"T_I": 0.75, "D_B": db_ref, "D_F": cfg["fast_deadline"], "T1_noserver": okN, "T1_server": okS}
    # ---------------- repeated splits: coverage of the Theorem-2 bound (200 splits) and 20 full-pipeline splits
    cov = []
    for sp in range(BASE["coverage_splits"]):
        c2, A2, B2, T2 = derive_config(items, 10000 + sp, None)
        escT = [i for i in T2 if items[i].conf < c2["theta"]]
        rate = sum(1 for i in escT if items[i].N <= c2["allow_chunks"] and items[i].lpred == items[i].label) / len(escT)
        cov.append({"split": sp, "theta": c2["theta"], "nhat": c2["allow_chunks"], "lower": c2["T2_lower"], "test_rate": rate, "covered": int(c2["T2_lower"] <= rate)})
    wcsv("coverage.csv", cov)
    srows = []
    for sp in range(BASE["pipeline_splits"]):
        c2, A2, B2, T2 = derive_config(items, 20000 + sp, None)
        for scn in ("iid", "burst", "tenant", "overload"):
            for pol in ("edf_inline", "mean_budget", "hfb", "dia"):
                rs = [run(pol, scn, items, T2, c2, ex, s, horizon=600) for s in range(3)]
                srows.append({"split": sp, "scenario": scn, "policy": pol, "theta": c2["theta"], "nhat": c2["allow_chunks"], "lower": c2["T2_lower"],
                              "useful": st.mean(r["useful_correct"] / r["jobs"] for r in rs), "wrong": st.mean(r["wrong_commit"] / r["jobs"] for r in rs),
                              "misses": sum(r["hard_miss"] for r in rs)})
    wcsv("splits.csv", srows)
    # ---------------- live campaign analysis
    live_rows, fid_rows, tail_rows = [], [], []
    camp = sorted(glob.glob(os.path.join(LV, "run_camp_*.jsonl"))) + sorted(glob.glob(os.path.join(LV, "run_r3camp_*.jsonl")))
    for p in camp + sorted(glob.glob(os.path.join(LV, "run_inj_*.jsonl"))) + sorted(glob.glob(os.path.join(LV, "run_r3inj_*.jsonl"))):
        lg = jl(p); meta = next(e for e in lg if e.get("e") == "meta"); c = meta["cfg"]
        segs = [e for e in lg if e.get("e") == "seg"]; com = [e for e in lg if e.get("e") == "commit"]
        tel = next((e["rows"] for e in lg if e.get("e") == "telemetry"), [])
        foreign = sorted({n for r in tel for n, _ in (r.get("ps") or []) if n not in ("qwen2.5:3b-instruct", "qwen2.5:14b", "qwen2.5:0.5b-instruct")})
        safe = [e for e in lg if e.get("e") == "safe_enter"]
        cr = next((e for e in lg if e.get("e") == "corunner"), None)
        row = {"run": os.path.basename(p)[4:-6], "policy": meta["policy"], "jobs": len(com),
               "misses": sum(1 for s in segs if s.get("miss")), "miss_brake": sum(1 for s in segs if s.get("miss") and s["kind"] == "brake"),
               "over_brake": sum(1 for s in segs if s["kind"] == "brake" and s["dur"] > c["C_brake"]),
               "over_fast": sum(1 for s in segs if s["kind"] == "fast" and s["dur"] > c["C_fast"]),
               "over_chunk": sum(1 for s in segs if s["kind"] == "chunk" and s["dur"] > c["qbar"]),
               "n_brake": sum(1 for s in segs if s["kind"] == "brake"), "n_fast": sum(1 for s in segs if s["kind"] == "fast"),
               "n_chunk": sum(1 for s in segs if s["kind"] == "chunk"),
               "useful": sum(1 for e in com if e["src"] != "fallback" and e["pred"] == e["label"]),
               "fallback": sum(1 for e in com if e["src"] == "fallback"), "wrong": sum(1 for e in com if e["src"] != "fallback" and e["pred"] != e["label"]),
               "esc_guar": sum(1 for e in com if e["src"] == "large" and e.get("lane") == "guar"),
               "esc_bg": sum(1 for e in com if e["src"] == "large" and e.get("lane") == "bg"),
               "load_mean": st.mean(r["load1"] for r in tel) if tel else 0.0, "gpu_max": max([r["gpu"] or 0 for r in tel] or [0]),
               "gpu_mean": st.mean([r["gpu"] or 0 for r in tel]) if tel else 0.0, "foreign_models": ";".join(foreign),
               "safe_entries": len(safe), "detect_s": (safe[0]["t"] - cr["window"][0]) if (safe and cr) else -1.0,
               "max_resp_brake": max([s["end"] - s["rel"] for s in segs if s["kind"] == "brake"] or [0]),
               "max_resp_fast": max([s["end"] - s["rel"] for s in segs if s["kind"] == "fast"] or [0])}
        trig = sorted(e["t"] for e in lg if e.get("e") == "overrun_trigger")
        dur, end = 0.0, -1.0
        for tt in trig:
            hold = c.get("safe_hold", 20.0)
            dur += min(tt + hold, c["horizon_s"]) - max(tt, end) if tt + hold > end else 0.0
            end = max(end, tt + hold)
        row["safe_duty"] = (dur / c["horizon_s"]) if trig else (-1.0 if safe else 0.0)  # -1: not computable (run predates trigger logging)
        row["session"] = "r3" if os.path.basename(p).startswith("run_r3") else "r2"
        rbs = sorted(s_["end"] - s_["rel"] for s_ in segs if s_["kind"] == "brake"); rfs = sorted(s_["end"] - s_["rel"] for s_ in segs if s_["kind"] == "fast")
        row["p99_resp_brake"] = q(rbs, .99) if rbs else 0.0; row["p99_resp_fast"] = q(rfs, .99) if rfs else 0.0
        # Shared nearest-order-statistic convention; n~40 gives p99 = maximum.
        row["p95_resp_brake"] = q(rbs, .95) if rbs else 0.0; row["p95_resp_fast"] = q(rfs, .95) if rfs else 0.0
        if cr:
            w0, w1 = cr["window"]
            row["miss_in_window"] = sum(1 for s in segs if s.get("miss") and w0 <= s["end"] <= w1 + c["fast_deadline"])
        live_rows.append(row)
    if live_rows:
        campr = [r for r in live_rows if r["run"].startswith("camp_") or r["run"].startswith("r3camp_")]
        exc = {}
        for kind, cb in (("brake", "C_brake"), ("fast", "C_fast"), ("chunk", "qbar")):
            n = sum(r[f"n_{kind}"] for r in campr); x = sum(r[f"over_{kind}"] for r in campr)
            ub = stats.cp_upper(x, n, 0.025); rate = n / (len(campr) * 120.0)
            exc[kind] = {"n": n, "x": x, "upper": ub, "per_s": rate, "mtbv_s": (1 / (ub * rate)) if ub > 0 else None,
                         "mtbv_point": (len(campr) * 120.0 / x) if x else None}
        nall = sum(exc[k]["n"] for k in exc); xall = sum(exc[k]["x"] for k in exc); uball = stats.cp_upper(xall, nall, 0.025)
        exc["all"] = {"n": nall, "x": xall, "upper": uball, "per_s": nall / (len(campr) * 120.0),
                      "mtbv_s": 1 / (uball * nall / (len(campr) * 120.0)), "mtbv_point": (len(campr) * 120.0 / xall) if xall else None}
        summary["live_exceed"] = exc
        resp_rows = []
        for pol, sess in [(p_, s_) for p_ in ("fifo", "edf", "mean", "hfb", "dia", "hfb_safe") for s_ in ("r2", "r3")]:
            segs = []
            for p in camp:
                lg = jl(p); meta = next(e for e in lg if e.get("e") == "meta")
                ps = "r3" if os.path.basename(p).startswith("run_r3") else "r2"
                if meta["policy"] == pol and ps == sess: segs += [e for e in lg if e.get("e") == "seg"]
            c = next(jl(p) for p in camp)[-1]["cfg"] if False else json.load(open(os.path.join(LV, "sizing.json")))["cfg"]
            rb = sorted(e["end"] - e["rel"] for e in segs if e["kind"] == "brake"); rf = sorted(e["end"] - e["rel"] for e in segs if e["kind"] == "fast")
            if not rb: continue
            resp_rows.append({"policy": pol, "session": sess, "n_brake": len(rb), "n_fast": len(rf), "p99_brake": q(rb, .99), "max_brake": rb[-1], "frac_brake": rb[-1] / c["brake_deadline"],
                              "p99_fast": q(rf, .99), "max_fast": rf[-1], "frac_fast": rf[-1] / c["fast_deadline"]})
        wcsv("live_response.csv", resp_rows)
        wcsv("live_runs.csv", live_rows, sorted({k for r in live_rows for k in r}, key=lambda k: list(live_rows[0].keys()).index(k) if k in live_rows[0] else 99))
        # fidelity: replay each live campaign stream in the simulator with the in-situ execution sampler
        for p in camp:
            lg = jl(p); meta = next(e for e in lg if e.get("e") == "meta"); c = meta["cfg"]; pol = LIVEMAP[meta["policy"]]
            fast_ev = sorted((e["rel"], e["id"]) for e in lg if e.get("e") == "seg" and e["kind"] == "fast")
            ids = {e["job"]: e for e in lg if e.get("e") == "commit"}
            # items: recover item ids by text order of the stream (stored in meta-less log) -> use labels/preds from logs
            stream = []
            for rel, jid in fast_ev:
                fe = next(e for e in lg if e.get("e") == "seg" and e["kind"] == "fast" and e["id"] == jid)
                stream.append((rel, items[fe["item"]], 1.0, False))
            c3 = dict(cfg); c3.update({k: c[k] for k in ("T_I", "brake_period", "brake_deadline", "fast_deadline", "decision_deadline", "Q", "P", "C_brake", "C_fast", "qbar", "chunk_med", "allow_chunks", "theta")})
            sims = [simulate(pol, stream, c3, ex, random.Random(s), c["horizon_s"]) for s in SEEDS]
            lr = next(r for r in live_rows if r["run"] == os.path.basename(p)[4:-6])
            fid_rows.append({"run": lr["run"], "policy": meta["policy"], "matched": len(stream), "jobs": lr["jobs"],
                             "live_useful": lr["useful"], "sim_useful": st.mean(o["useful_correct"] for o in sims),
                             "live_fallback": lr["fallback"], "sim_fallback": st.mean(o["fallback"] for o in sims),
                             "live_miss": lr["misses"], "sim_miss": st.mean(o["hard_miss"] for o in sims)})
            # tail fidelity (A15): campaign runs are held out from calibration (run_calib_* sized the bounds)
            segs_run = [e for e in lg if e.get("e") == "seg"]
            sims_od = [simulate(pol, stream, c3, run_exec(segs_run, ex), random.Random(s), c["horizon_s"]) for s in SEEDS]
            tail_rows.append({"run": lr["run"], "policy": meta["policy"], "session": lr["session"], "n_brake": sum(1 for e in segs_run if e["kind"] == "brake"),
                              "live_p95_brake": lr["p95_resp_brake"], "sim_p95_brake": st.mean(o["p95_resp_brake"] for o in sims),
                              "od_p95_brake": st.mean(o["p95_resp_brake"] for o in sims_od),
                              "live_p95_fast": lr["p95_resp_fast"], "sim_p95_fast": st.mean(o["p95_resp_fast"] for o in sims),
                              "od_p95_fast": st.mean(o["p95_resp_fast"] for o in sims_od),
                              "live_max_brake": lr["max_resp_brake"], "sim_max_brake": max(o["max_resp_brake"] for o in sims),
                              "live_max_fast": lr["max_resp_fast"], "sim_max_fast": max(o["max_resp_fast"] for o in sims),
                              "live_mean_brake": st.mean(e["dur"] for e in segs_run if e["kind"] == "brake"),
                              "live_mean_fast": st.mean(e["dur"] for e in segs_run if e["kind"] == "fast"),
                              "live_overruns": lr["over_brake"] + lr["over_fast"] + lr["over_chunk"],
                              "sim_overruns": st.mean(o["overruns"] for o in sims)})
        wcsv("fidelity.csv", fid_rows)
        wcsv("fidelity_tails.csv", tail_rows)
    # ---------------- counterfactual replay of the round-1 contaminated DIA run under all policies
    cpath = os.path.join(TR, "proto_dia_run1_contaminated.jsonl")
    if os.path.exists(cpath):
        cs_ = [e for e in jl(cpath) if e.get("e") == "seg"]
        exc = Exec([e["end"] - e["start"] for e in cs_ if e["kind"] == "brake"], [e["end"] - e["start"] for e in cs_ if e["kind"] == "fast"],
                   [e["dur"] for e in cs_ if e["kind"] == "chunk"], [e["dur"] for e in cs_ if e["kind"] == "chunk"],
                   [e["dur"] * 3 for e in cs_ if e["kind"] == "chunk"])
        pc = {"brake_period": 1.5, "brake_deadline": 1.5, "T_I": 1.0, "fast_deadline": 2.0, "Q": 0.65, "P": 1.4, "qbar": 0.629, "C_brake": 0.055, "C_fast": 0.223}
        pstream = json.load(open(os.path.join(ROOT, "src/proto_stream.json")))
        c4 = dict(cfg); c4.update(pc)
        crows = []
        for pol in MAIN + ["dia_nosafe"]:
            ms = [simulate(pol, [(ta, items[i], 1.0, False) for ta, i in pstream], c4, exc, random.Random(s), 150.0) for s in SEEDS]
            crows.append({"policy": pol, "misses": st.mean(o["hard_miss"] for o in ms), "useful": st.mean(o["useful_correct"] for o in ms)})
        wcsv("contaminated_replay.csv", crows)
        summary["contaminated"] = {"brake_med": q([e["end"] - e["start"] for e in cs_ if e["kind"] == "brake"], .5),
                                   "fast_med": q([e["end"] - e["start"] for e in cs_ if e["kind"] == "fast"], .5)}
    # ---------------- summary
    def mr(scn, pol): return next(r for r in main_rows if r["scenario"] == scn and r["policy"] == pol)
    summary["headline"] = {f"{s}:{p}": {k: mr(s, p)[k] for k in ("useful", "fallback", "wrong", "hard_miss", "miss_seeds", "d_vs_dia", "p_holm")} for s in SCEN for p in ALLP}
    summary["coverage"] = {"splits": len(cov), "covered": sum(r["covered"] for r in cov) / len(cov), "nominal": 1 - BASE["delta"] / 2,
                           "lower_med": q([r["lower"] for r in cov], .5), "theta_range": [min(r["theta"] for r in cov), max(r["theta"] for r in cov)],
                           "nhat_values": sorted({r["nhat"] for r in cov})}
    summary["T2"] = {"lower_bound": cfg["T2_lower"], "n": cfg["T2_n"], "x": cfg["T2_x"],
                     "by_scn": {s: [mr(s, "dia")["admitted"], mr(s, "dia")["admitted_ok_correct"]] for s in SCEN}}
    al = [r["alarm_time"] for r in raw if r["policy"] == "dia" and r["scenario"] in ("drift", "promptdrift") and r["alarm_time"] is not None]
    summary["drift_alarm"] = {s: [r["alarm_time"] - HORIZON / 2 for r in raw if r["policy"] == "dia" and r["scenario"] == s and r["alarm_time"] is not None] for s in ("drift", "promptdrift")}
    summary["false_alarms"] = sum(1 for r in raw if r["policy"] == "dia" and r["scenario"] not in ("drift", "promptdrift") and r["alarm_time"] is not None)
    # A6: every promise whose escalation fits its allowance (N <= n_hat) must finish by d_j - mu while E1 holds
    summary["finish_bound_check"] = {s: {"within_allow": sum(r["promise_within_allow"] for r in raw if r["policy"] == "dia" and r["scenario"] == s),
                                         "late": sum(r["promise_bound_viol"] for r in raw if r["policy"] == "dia" and r["scenario"] == s),
                                         "overruns": sum(r["overruns"] for r in raw if r["policy"] == "dia" and r["scenario"] == s)} for s in SCEN}
    summary["live"] = live_rows; summary["fidelity"] = fid_rows; summary["fidelity_tails"] = tail_rows;summary["trace_stats"] = trows; summary["chunking"] = crow; summary["interference"] = irows
    summary["insitu"] = brows
    env = json.load(open(os.path.join(TR, "collection_env.json")))
    la = [float(x) for e in ("env_start", "env_end") for x in re.findall(r"load averages?: ([\d.]+)", env[e]["uptime"])]
    summary["env"] = {"load_start": la[0], "load_end": la[-1], "ollama": env["env_start"]["ollama_version"]}
    summary["n_items"] = len(items)
    cpth = os.path.join(LV, "coldstart_calib_dia.jsonl")
    if os.path.exists(cpth):
        summary["coldstart_fast_max"] = max(e["dur"] for e in jl(cpth) if e.get("e") == "seg" and e["kind"] == "fast")
    summary["evidence_provenance"] = {
        "cohort": "historical-pre-v3", "matched_v3_completion_validated": False,
        "quantile": "x[floor(p*(n-1)+0.5)], zero-based, no interpolation",
        "note": "Reanalysis of unchanged historical traces; not a new live executor experiment"}
    json.dump(summary, open(os.path.join(RES, "summary.json"), "w"), indent=1, sort_keys=True, default=float)
    print("theta", round(cfg["theta"], 4), "nhat", cfg["allow_chunks"], "wc", cfg["allow_chunks_wc"], "qbar", cfg["qbar"], "Q,P", cfg["Q"], cfg["P"],
          "T1", cfg["T1_ok"], round(cfg["T1_slack"] or 0, 3), "T2", round(cfg["T2_lower"], 3), "thetaL", round(cfg["theta_large"], 3))
    for r in main_rows:
        if r["policy"] in MAIN:
            print(f'{r["scenario"]:11s} {r["name"]:22s} useful {r["useful"]:.3f} d {r["d_vs_dia"]:+.3f} wrong {r["wrong"]:.3f} miss {r["hard_miss"]:5d} ({r["miss_seeds"]}) guar {r["ontime_guar"]} bg {r["ontime_bg"]} p {r["p_holm"]:.3g}')


if __name__ == "__main__":
    main()
