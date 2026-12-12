"""Live runs of the proposed default (hfb_safe = DIA) with same-session comparators (hfb, fifo), plus injection runs.
Uses the live configuration from live2/sizing.json and the exclusive-access marker protocol of live_campaign.py."""
import json, os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import live_campaign as L

def main():
    calA, calB, test = L.split(); theta = L.theta_from(calA)
    cfg = json.load(open(os.path.join(L.LV, "sizing.json")))["cfg"]
    L.wait_exclusive("round3-start")
    order = [(p, k) for k in range(5) for p in ("hfb_safe", "hfb", "fifo")]
    random.Random(3033).shuffle(order)
    for p, k in order:
        L.run_policy(p, cfg, L.make_stream(cfg["T_I"], L.HZ, 100 + k, test, theta), f"r3camp_{p}_{k}")
    inj = [(p, k) for k in range(3) for p in ("hfb_safe", "hfb")]
    random.Random(3034).shuffle(inj)
    for p, k in inj:
        L.run_policy(p, cfg, L.make_stream(cfg["T_I"], L.HZ, 500 + k, test, theta), f"r3inj_{p}_{k}", corunner=(L.HZ / 3, 2 * L.HZ / 3))
    os.remove(L.MARK); L.log("round3 live done; marker removed")

if __name__ == "__main__":
    try:
        main()
    finally:
        if os.path.exists(L.MARK):
            os.remove(L.MARK)
