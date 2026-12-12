"""`make all` step (PLAN.md A2): runtime overheads that Assumption (A4) says are covered by C_i and mu, measured
post hoc on the frozen live logs (descriptive diagnostics, not WCETs).

  dispatch gap : start of a hard segment minus end of the previous segment, when that hard job was already released
                 (the dispatcher had work and the accelerator idled only for selection, logging and HTTP set-up);
  commit delay : time of a commit event minus its nominal instant r_j + D - mu (timer lateness).
Writes results/overheads.csv (one row per quantity).
"""
import csv, glob, json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LV = os.path.join(ROOT, "results", "traces", "live2"); RES = os.path.join(ROOT, "results")


from stats import empirical_quantile as q



def main():
    gaps, delays, nruns = [], [], 0
    for p in sorted(glob.glob(os.path.join(LV, "run_*.jsonl"))):
        with open(p) as f:
            lg = [json.loads(l) for l in f]
        meta = next(e for e in lg if e.get("e") == "meta"); c = meta["cfg"]; nruns += 1
        segs = sorted((e for e in lg if e.get("e") == "seg"), key=lambda e: e["start"])
        for a, b in zip(segs, segs[1:]):
            if b["kind"] in ("brake", "fast") and b["rel"] <= a["end"]:
                gaps.append(b["start"] - a["end"])
        rel = {e["id"]: e["rel"] for e in segs if e["kind"] == "fast"}
        for e in lg:
            if e.get("e") == "commit" and e["job"] in rel:
                delays.append(e["t"] - (rel[e["job"]] + c["decision_deadline"] - c["commit_margin"]))
    rows = [{"quantity": "dispatch_gap_s", "runs": nruns, "n": len(gaps), "median": q(gaps, .5), "p99": q(gaps, .99), "max": max(gaps)},
            {"quantity": "commit_delay_s", "runs": nruns, "n": len(delays), "median": q(delays, .5), "p99": q(delays, .99), "max": max(delays)}]
    with open(os.path.join(RES, "overheads.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    for r in rows:
        print(f"{r['quantity']}: n={r['n']} over {r['runs']} runs, median {1000 * r['median']:.2f} ms, p99 {1000 * r['p99']:.2f} ms, max {1000 * r['max']:.2f} ms")


if __name__ == "__main__":
    main()
