"""Chunk-size sweep (member B; output prefix C-): in-dispatcher chunk-size sweep (k), calibrated separately for every k on this machine.

Usage (see RUNNING.md and handouts/HANDOUT_B.md):
  python src/sweep_chunk.py --machine-id <id> --dry-run     # print the plan, no Ollama needed
  python src/sweep_chunk.py --machine-id <id> --sanity      # ~3 min smoke test into results/traces/live3/_sanity/
  python src/sweep_chunk.py --machine-id <id>               # the full experiment (resumable)
"""
import argparse, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import live3_common as X

HERE = os.path.dirname(os.path.abspath(__file__))


def region(cal, T_list):
    """Shortest certifiable brake deadline without the server, per job period, for this k's in-situ bounds."""
    return {str(T): X.min_brake_deadline(cal["C_brake"], cal["C_fast"], cal["qbar"], T, cal["cfg"]["fast_deadline"]) for T in T_list}


def build_plan(conf, k, cfg, sanity):
    reps = X.SANITY["reps"] if sanity else conf["reps"]
    plan = [{"tag": f"{p}_{r}", "policy": p, "cfg": cfg, "stream_seed": conf["stream_seed_base"] + r, "corunner": None}
            for r in range(reps) for p in conf["policies"]]
    return X.shuffled(plan, conf["order_seed"] + k)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--machine-id", required=True)
    ap.add_argument("--config", default=os.path.join(HERE, "sweep_chunk.json"))
    ap.add_argument("--sanity", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    X.check_id(a.machine_id)
    conf = json.load(open(a.config))
    horizon = X.SANITY["horizon_s"] if a.sanity else float(conf["horizon_s"])
    ks = conf["ks"][1:2] if a.sanity else conf["ks"]  # sanity: k = 8 only, same code path
    calA, test, theta, unc = X.split_and_theta()
    if a.sanity:
        unc = unc[: X.SANITY["n_unc"]]
    if a.dry_run:
        print(f"DRY RUN: k in {ks}; per k: chunked re-measurement of {len(unc)} uncertain items, 3 calibration runs, "
              f"then {len(build_plan(conf, ks[0], {}, a.sanity))} dispatcher runs ({', '.join(conf['policies'])}) of ~{horizon + 10:.0f} s")
        for k in ks:
            for i, r in enumerate(build_plan(conf, k, {}, a.sanity)):
                print(f"  k={k:<3} {i:2d} {r['tag']:<14} {r['policy']:<10} seed={r['stream_seed']}")
        return ks
    out = X.out_dir("C", a.machine_id, a.sanity)
    try:
        X.record_env(out, {"member": "C", "experiment": "sweep_chunk", "sanity": a.sanity, "config": conf})
        X.ensure_incidents(out, "C")
        X.L.wait_exclusive("sweep_chunk")
        for k in ks:
            d = os.path.join(out, f"k{k}"); os.makedirs(d, exist_ok=True)
            X.L.log(f"=== k = {k} ===")
            cal = X.calibrate(d, k, unc, calA, test, theta, horizon)
            json.dump(region(cal, conf["region_T_I"]), open(os.path.join(d, "region.json"), "w"), indent=1)
            X.run_plan(d, build_plan(conf, k, cal["cfg"], a.sanity), conf["order_seed"] + k, theta, test, horizon)
        X.L.log("sweep_chunk complete:", out)
    finally:
        X.guard_marker()


if __name__ == "__main__":
    main()
