"""`make all` step (PLAN.md A31): sensitivity of the drift monitor (DIA+G) to the CUSUM threshold h.

The paper uses h = 6 (base_config.json) and the monitor population of decision D1 (promised escalations only).
For each h we rerun DIA+G in every scenario with the same seeds and inputs as the main campaign and report:
alarms and detection delay after the shift (drift, prompt drift), false alarms in the other scenarios, and the
kept-and-correct rate of promises. Writes results/monitor_h_sweep.csv. h = 6 must reproduce the main results.
"""
import csv, os, statistics as st, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import experiments as E

HS = (3.0, 4.0, 5.0, 6.0, 8.0)
SHIFTED = ("drift", "promptdrift")


def main():
    items, _, _ = E.load_items()
    ex, _ = E.insitu_exec()
    cfg, calA, calB, test = E.derive_config(items, E.BASE["split_seed"], None)
    rows = []
    for h in HS:
        c = dict(cfg); c["cusum_h"] = h
        raw = {s: [E.run("dia", s, items, test, c, ex, seed) for seed in E.SEEDS] for s in E.SCEN}
        r = {"h": h}
        for s in SHIFTED:
            d = [o["alarm_time"] - E.HORIZON / 2 for o in raw[s] if o["alarm_time"] is not None]
            r[f"{s}_alarms"] = len(d); r[f"{s}_runs"] = len(raw[s])
            r[f"{s}_delay_min"], r[f"{s}_delay_med"], r[f"{s}_delay_max"] = (min(d), st.median(d), max(d)) if d else (None, None, None)
            pr = sum(o["promised"] for o in raw[s])
            r[f"{s}_kept_correct"] = sum(o["promise_kept_correct"] for o in raw[s]) / pr if pr else None
        nom = [o for s in E.SCEN if s not in SHIFTED for o in raw[s]]
        r["false_alarm_runs"] = sum(o["alarm_time"] is not None for o in nom); r["nominal_runs"] = len(nom)
        r["early_alarm_runs"] = sum(o["alarm_time"] is not None and o["alarm_time"] < E.HORIZON / 2 for s in SHIFTED for o in raw[s])
        rows.append(r)
        print(f"h={h}: drift alarms {r['drift_alarms']}/{r['drift_runs']} delay {r['drift_delay_min']}..{r['drift_delay_max']}; "
              f"promptdrift {r['promptdrift_alarms']}/{r['promptdrift_runs']}; false alarms {r['false_alarm_runs']}/{r['nominal_runs']}; "
              f"alarms before the shift {r['early_alarm_runs']}")
    with open(os.path.join(E.RES, "monitor_h_sweep.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)


if __name__ == "__main__":
    main()
