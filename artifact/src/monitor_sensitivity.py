"""`make all` step (PLAN.md A1): sensitivity of the promise-lane results to the drift-monitor population (decision D1).

Compares the archived outputs produced before D1 (CUSUM also updated by completed background escalations,
results/archive/pre-D1-monitor/) with the current outputs (CUSUM updated by promised escalations only, as in the
paper). Only the DIA+G family uses the monitor; the default DIA (hfb_safe) and the hard path are unaffected.
Writes results/monitor_sensitivity.csv.
"""
import csv, json, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "results"); OLD = os.path.join(RES, "archive", "pre-D1-monitor")
SCN = ("iid", "burst", "markov", "overload", "drift", "promptdrift", "hardburst", "stress")
COLS = ("useful", "promised", "promise_kept", "hard_miss")


def rows(d):
    return {(r["scenario"], r["policy"]): r for r in csv.DictReader(open(os.path.join(d, "sim_main.csv")))}


def main():
    old, new = rows(OLD), rows(RES)
    so, sn = json.load(open(os.path.join(OLD, "summary.json"))), json.load(open(os.path.join(RES, "summary.json")))
    out = []
    for s in SCN:
        o, n = old[(s, "dia")], new[(s, "dia")]
        r = {"scenario": s}
        for c in COLS:
            r[f"{c}_old"], r[f"{c}_new"] = o[c], n[c]
        r["alarms_old"] = len(so["drift_alarm"].get(s, [])) if s in ("drift", "promptdrift") else ""
        r["alarms_new"] = len(sn["drift_alarm"].get(s, [])) if s in ("drift", "promptdrift") else ""
        out.append(r)
    out.append({"scenario": "false_alarms_all_nominal", "alarms_old": so["false_alarms"], "alarms_new": sn["false_alarms"]})
    # Compare monitor/service outcomes only: archived quantiles use a different estimator.
    # Quantile-only changes must not be attributed to the D1 monitor revision.
    changed = sorted(k for k in new if k in old and any(old[k][c] != new[k][c] for c in COLS))
    shift = max(abs(float(new[k]["useful"]) - float(old[k]["useful"])) for k in new if k in old)
    out.append({"scenario": "changed_cells", "alarms_new": ";".join(f"{s}:{p}" for s, p in changed)})
    out.append({"scenario": "max_useful_shift_pts", "alarms_new": f"{100 * shift:.1f}"})
    for s in ("drift", "promptdrift"):
        a, b = so["drift_alarm"].get(s, []), sn["drift_alarm"].get(s, [])
        out.append({"scenario": f"{s}_alarm_delay_s", "alarms_old": f"{min(a):.1f}..{max(a):.1f}" if a else "",
                    "alarms_new": f"{min(b):.1f}..{max(b):.1f}" if b else ""})
    cols = sorted({k for r in out for k in r}, key=lambda k: (k != "scenario", k))
    with open(os.path.join(RES, "monitor_sensitivity.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(out)
    print("monitor sensitivity: dia rows for", len(SCN), "scenarios ->", "results/monitor_sensitivity.csv")


if __name__ == "__main__":
    main()
