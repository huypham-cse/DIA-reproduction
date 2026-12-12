"""Analysis of the new live experiments (PLAN.md A22-A23, MANIFEST.md 1.2): one report per machine, never pooled.

  python src/live3_analysis.py                 # every results/traces/live3/<member>-<machine>/ folder
  python src/live3_analysis.py --sanity        # the _sanity/ folders (plumbing check only, not results)

Writes results/live3_<member>-<machine>_runs.csv and ..._summary.csv; prints missing or incomplete runs (see
run_order.csv) and exits with code 1 if any planned run is missing, so an incomplete folder is never analysed silently.
"""
import argparse, csv, glob, json, os, statistics as st, sys


def jl(path):
    with open(path) as f:
        return [json.loads(l) for l in f]
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE3 = os.path.join(ROOT, "results", "traces", "live3")
RES = os.path.join(ROOT, "results")
OURS = ("qwen2.5:3b-instruct", "qwen2.5:14b", "qwen2.5:0.5b-instruct")


from stats import empirical_quantile as q



def run_row(path):
    """Per-run metrics; definitions identical to the live2 analysis in experiments.py (misses, overruns, useful)."""
    lg = jl(path)
    meta = next(e for e in lg if e.get("e") == "meta"); c = meta["cfg"]
    segs = [e for e in lg if e.get("e") == "seg"]; com = [e for e in lg if e.get("e") == "commit"]
    tel = next((e["rows"] for e in lg if e.get("e") == "telemetry"), [])
    rb = [s["end"] - s["rel"] for s in segs if s["kind"] == "brake"]; rf = [s["end"] - s["rel"] for s in segs if s["kind"] == "fast"]
    ch = [s["dur"] for s in segs if s["kind"] == "chunk"]
    cr = next((e for e in lg if e.get("e") == "corunner"), None)
    return {"run": os.path.basename(path)[4:-6], "policy": meta["policy"], "jobs": len(com),
            "T_I": c["T_I"], "brake_deadline": c["brake_deadline"], "fast_deadline": c["fast_deadline"], "chunk": c.get("chunk"),
            "injection": int(cr is not None),
            "misses": sum(1 for s in segs if s.get("miss")), "miss_brake": sum(1 for s in segs if s.get("miss") and s["kind"] == "brake"),
            "over_brake": sum(1 for s in segs if s["kind"] == "brake" and s["dur"] > c["C_brake"]),
            "over_fast": sum(1 for s in segs if s["kind"] == "fast" and s["dur"] > c["C_fast"]),
            "over_chunk": sum(1 for s in segs if s["kind"] == "chunk" and s["dur"] > c["qbar"]),
            "useful": sum(1 for e in com if e["src"] != "fallback" and e["pred"] == e["label"]),
            "fallback": sum(1 for e in com if e["src"] == "fallback"),
            "wrong": sum(1 for e in com if e["src"] != "fallback" and e["pred"] != e["label"]),
            "esc_large": sum(1 for e in com if e["src"] == "large"),
            "safe_entries": sum(1 for e in lg if e.get("e") == "safe_enter"),
            "n_brake": len(rb), "n_fast": len(rf), "p99_resp_brake": q(rb, .99), "max_resp_brake": max(rb) if rb else None,
            "p99_resp_fast": q(rf, .99), "max_resp_fast": max(rf) if rf else None,
            "n_chunk": len(ch), "chunk_med": q(ch, .5), "chunk_max": max(ch) if ch else None,
            "foreign_models": ";".join(sorted({n for r in tel for n, _ in (r.get("ps") or []) if n not in OURS}))}


def wcsv(name, rows):
    if not rows:
        return
    cols = list(rows[0].keys())
    with open(os.path.join(RES, name), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(rows)


def planned(d):
    fn = os.path.join(d, "run_order.csv")
    if not os.path.exists(fn):
        return None
    with open(fn) as f:
        return [l.split(",")[1] for l in f.read().splitlines()[2:] if l.strip()]


def check_complete(d):
    plan = planned(d)
    if plan is None:
        return [f"{d}: run_order.csv missing"]
    return [f"{d}: run_{t}.jsonl missing" for t in plan if not os.path.exists(os.path.join(d, f"run_{t}.jsonl"))]


def analyse_B(d):
    rows = [run_row(p) for p in sorted(glob.glob(os.path.join(d, "run_*.jsonl"))) if not os.path.basename(p).startswith("run_calib_")]
    for r in rows:
        parts = r["run"].split("_")
        r["group"] = "tightinj" if parts[0] == "tightinj" else ("hardonly_" + parts[1] if parts[0] == "hardonly" else parts[0])
    summ = []
    for g in sorted({(r["group"], r["policy"]) for r in rows}):
        rs = [r for r in rows if (r["group"], r["policy"]) == g]
        summ.append({"group": g[0], "policy": g[1], "runs": len(rs), "T_I": rs[0]["T_I"], "brake_deadline": rs[0]["brake_deadline"],
                     "misses": sum(r["misses"] for r in rs), "overruns": sum(r["over_brake"] + r["over_fast"] + r["over_chunk"] for r in rs),
                     "useful_mean": st.mean(r["useful"] for r in rs), "useful_sd": st.stdev(r["useful"] for r in rs) if len(rs) > 1 else 0.0,
                     "jobs_mean": st.mean(r["jobs"] for r in rs), "safe_entries": sum(r["safe_entries"] for r in rs),
                     "max_resp_brake": max(r["max_resp_brake"] or 0 for r in rs), "max_resp_fast": max(r["max_resp_fast"] or 0 for r in rs),
                     "foreign_runs": sum(1 for r in rs if r["foreign_models"])})
    return rows, summ


def analyse_C(d):
    rows, summ = [], []
    for kd in sorted(glob.glob(os.path.join(d, "k*")), key=lambda p: int(os.path.basename(p)[1:])):
        k = int(os.path.basename(kd)[1:])
        with open(os.path.join(kd, "sizing.json")) as f: sz = json.load(f)
        with open(os.path.join(kd, "region.json")) as f: reg = json.load(f)
        ch = jl(os.path.join(kd, "chunked_all.jsonl"))
        first = [r["chunks"][0] for r in ch if r["chunks"]]; later = [x for r in ch for x in r["chunks"][1:]]
        rr = [run_row(p) for p in sorted(glob.glob(os.path.join(kd, "run_*.jsonl"))) if not os.path.basename(p).startswith("run_calib_")]
        for r in rr:
            r["k"] = k
        rows += rr
        summ.append({"k": k, "items": len(ch), "large_acc": sum(r["pred"] == r["label"] for r in ch) / len(ch),
                     "N_med": q([r["N"] for r in ch], .5), "N_max": max(r["N"] for r in ch), "nhat": sz["nhat"],
                     "first_chunk_med": q(first, .5), "later_chunk_med": q(later, .5) if later else None,
                     "esc_time_med": q([sum(r["chunks"]) for r in ch], .5),
                     "C_brake": sz["C_brake"], "C_fast": sz["C_fast"], "qbar": sz["qbar"], "chunk_med_insitu": sz["chunk_med"],
                     **{f"DBmin_TI{t}": v for t, v in reg.items()},
                     "runs": len(rr), "misses": sum(r["misses"] for r in rr), "useful_mean": st.mean(r["useful"] for r in rr) if rr else None})
    if summ:  # prefix-resubmission overhead relative to the largest k on the same machine
        ref = summ[-1]["esc_time_med"]
        for s in summ:
            s["esc_time_vs_kmax"] = s["esc_time_med"] / ref if ref else None
    return rows, summ


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sanity", action="store_true")
    a = ap.parse_args(argv)
    base = os.path.join(LIVE3, "_sanity") if a.sanity else LIVE3
    dirs = sorted(p for p in glob.glob(os.path.join(base, "[BC]-*")) if os.path.isdir(p))
    if not dirs:
        print(f"no live3 data under {base}; nothing to analyse")
        return 0
    problems = []
    for d in dirs:
        name = ("sanity_" if a.sanity else "") + os.path.basename(d)
        if os.path.basename(d).startswith("B-"):
            problems += check_complete(d)
            rows, summ = analyse_B(d)
        else:
            for kd in glob.glob(os.path.join(d, "k*")):
                problems += check_complete(kd)
            rows, summ = analyse_C(d)
        wcsv(f"live3_{name}_runs.csv", rows); wcsv(f"live3_{name}_summary.csv", summ)
        print(f"{name}: {len(rows)} runs analysed -> results/live3_{name}_*.csv")
    for p in problems:
        print("MISSING:", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
