"""Load sweep (member B): live slack/load sweep, DIA (hfb_safe) vs Hard-first BG (hfb) with a hard-only reference (fast_only).

Usage (see RUNNING.md and handouts/HANDOUT_B.md):
  python src/sweep_load.py --machine-id <id> --dry-run     # print the plan, no Ollama needed
  python src/sweep_load.py --machine-id <id> --sanity      # ~5 min smoke test into results/traces/live3/_sanity/
  python src/sweep_load.py --machine-id <id>               # the full experiment (resumable)
"""
import argparse, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import live3_common as X

HERE = os.path.dirname(os.path.abspath(__file__))


def level_cfgs(base, levels, Cb, Cf, qb):
    """One live configuration per level: T_I from the level, brake period = deadline = slack_factor x the shortest
    certifiable deadline without the server (Theorem 1 with this machine's in-situ bounds)."""
    out = {}
    for lv in levels:
        dmin = X.min_brake_deadline(Cb, Cf, qb, lv["T_I"], base["fast_deadline"])
        if dmin is None:
            raise SystemExit(f"level {lv['name']}: no brake deadline <= 40 s passes Theorem 1 at T_I={lv['T_I']}")
        DB = round(dmin * lv["slack_factor"], 2)
        c = dict(base); c.update(T_I=lv["T_I"], brake_period=DB, brake_deadline=DB, level=lv["name"], DB_min=dmin,
                                 slack_factor=lv["slack_factor"])
        out[lv["name"]] = c
    return out


def build_plan(conf, cfgs, sanity):
    reps = X.SANITY["reps"] if sanity else conf["reps"]
    levels = [conf["levels"][0]] if sanity else conf["levels"]
    plan = []
    for lv in levels:
        c = cfgs[lv["name"]]
        for k in range(X.SANITY["reps"] if sanity else conf["reference_reps"]):
            plan.append({"tag": f"hardonly_{lv['name']}_{k}", "policy": conf["reference_policy"], "cfg": c,
                         "stream_seed": conf["stream_seed_base"] + k, "corunner": None})
        for k in range(reps):
            for p in conf["policies"]:
                plan.append({"tag": f"{lv['name']}_{p}_{k}", "policy": p, "cfg": c, "stream_seed": conf["stream_seed_base"] + k, "corunner": None})
    ti = conf.get("tight_injection", {})
    if ti.get("enabled"):
        c = cfgs[ti["level"]] if not sanity else cfgs[levels[0]["name"]]
        H = c["horizon_s"]
        for k in range(X.SANITY["reps"] if sanity else ti["reps"]):
            for p in ti["policies"]:
                plan.append({"tag": f"tightinj_{p}_{k}", "policy": p, "cfg": c, "stream_seed": ti["stream_seed_base"] + k,
                             "corunner": (H / 3, 2 * H / 3)})
    return X.shuffled(plan, conf["order_seed"])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--machine-id", required=True)
    ap.add_argument("--config", default=os.path.join(HERE, "sweep_load.json"))
    ap.add_argument("--sanity", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    X.check_id(a.machine_id)
    conf = json.load(open(a.config))
    horizon = X.SANITY["horizon_s"] if a.sanity else float(conf["horizon_s"])
    calA, test, theta, unc = X.split_and_theta()
    if a.sanity:
        unc = unc[: X.SANITY["n_unc"]]
    if a.dry_run:  # illustration only: frozen live2 bounds stand in for this machine's calibration
        sz = json.load(open(os.path.join(X.L.TR, "live2", "sizing.json")))
        base = dict(sz["cfg"]); base.update(horizon_s=horizon, chunk=conf["chunk"])
        cfgs = level_cfgs(base, conf["levels"], sz["C_brake"], sz["C_fast"], sz["qbar"])
        plan = build_plan(conf, cfgs, a.sanity)
        print("DRY RUN (bounds from live2/sizing.json, for illustration only; the real run calibrates this machine)")
        for name, c in cfgs.items():
            print(f"  {name}: T_I={c['T_I']} D_B=T_B={c['brake_deadline']} (min certifiable {c['DB_min']}) D_F={c['fast_deadline']}")
        for i, r in enumerate(plan):
            print(f"  {i:3d} {r['tag']:<22} {r['policy']:<10} seed={r['stream_seed']}{'  +injection' if r['corunner'] else ''}")
        print(f"{len(plan)} runs x ~{horizon + 10:.0f} s each, plus calibration")
        return plan
    out = X.out_dir("B", a.machine_id, a.sanity)
    try:
        X.record_env(out, {"member": "B", "experiment": "sweep_load", "sanity": a.sanity, "config": conf})
        X.ensure_incidents(out, "B")
        X.L.wait_exclusive("sweep_load")
        cal = X.calibrate(out, conf["chunk"], unc, calA, test, theta, horizon)
        cfgs = level_cfgs(cal["cfg"], conf["levels"], cal["C_brake"], cal["C_fast"], cal["qbar"])
        json.dump(cfgs, open(os.path.join(out, "levels.json"), "w"), indent=1)
        X.run_plan(out, build_plan(conf, cfgs, a.sanity), conf["order_seed"], theta, test, horizon)
        X.L.log("sweep_load complete:", out)
    finally:
        X.guard_marker()


if __name__ == "__main__":
    main()
