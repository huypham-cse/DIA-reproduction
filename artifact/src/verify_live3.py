"""Independent audit of the live3 data (PLAN A22). Read-only. From artifact/:
   python src/verify_live3.py results/traces/live3/B-<id> results/traces/live3/C-<id>
Exit code 1 on any failed check."""
import json, math, os, sys, csv, statistics as st, collections, datetime
sys.path.insert(0, "src")
import live3_common as X, sweep_load as SL, sweep_chunk as SC
L = X.L
BD, CD = sys.argv[1], sys.argv[2]
FAIL = []
def chk(cond, msg):
    if not cond: FAIL.append(msg); print("FAIL:", msg)
def jl(p): return [json.loads(l) for l in open(p)]
calA, test, theta, unc = X.split_and_theta()

def audit_sizing(d, k):
    sz = json.load(open(os.path.join(d, "sizing.json")))
    ch = {r["id"]: r for r in jl(os.path.join(d, "chunked_all.jsonl"))}
    chk(sorted(ch) == unc, f"{d}: chunked_all ids != the {len(unc)} uncertain items ({len(ch)})")
    chk(all(r.get("k", k) == k for r in ch.values()), f"{d}: chunked_all k mismatch")
    nhat = X.nhat_from(ch, calA)
    segs = [e for p in ("dia", "edf", "fifo") for e in jl(os.path.join(d, f"run_calib_{p}.jsonl")) if e.get("e") == "seg"]
    mx = {kd: max(e["dur"] for e in segs if e["kind"] == kd) for kd in ("brake", "fast", "chunk")}
    M = L.B["insitu_margin"]
    Cb, Cf, qb = round(mx["brake"] * M, 3), round(mx["fast"] * M, 3), round(mx["chunk"] * M, 3)
    sized = L.size_config(Cb, Cf, qb, nhat)
    chk((sz["C_brake"], sz["C_fast"], sz["qbar"], sz["nhat"]) == (Cb, Cf, qb, nhat), f"{d}: bounds/nhat not reproducible {(sz['C_brake'], sz['C_fast'], sz['qbar'], sz['nhat'])} vs {(Cb, Cf, qb, nhat)}")
    chk(sz["sized"] == sized, f"{d}: sized config not reproducible")
    chk(abs(sz["chunk_med"] - st.median(e["dur"] for e in segs if e["kind"] == "chunk")) < 1e-12, f"{d}: chunk_med")
    chk(sz["cfg"]["theta"] == theta and sz["cfg"]["chunk"] == k, f"{d}: theta/k in cfg")
    for p in ("dia", "edf", "fifo"):
        m = [e for e in jl(os.path.join(d, f"run_calib_{p}.jsonl")) if e["e"] == "meta"][0]
        st_ids = L.make_stream(m["cfg"]["T_I"], m["cfg"]["horizon_s"], 991, test, theta)
        chk(stream_ok(os.path.join(d, f"run_calib_{p}.jsonl"), st_ids), f"{d}: calib_{p} stream mismatch")
    return sz

def stream_ok(path, st_ids):
    ev = jl(path)
    fast = {e["id"]: e["item"] for e in ev if e["e"] == "seg" and e["kind"] == "fast"}
    exp = {j: it for j, (ta, it) in enumerate(st_ids)}
    return all(exp.get(j) == it for j, it in fast.items()) and len(fast) >= len(exp) - 2

def audit_run(path, cfg, seed, corunner, policy, tag, rows):
    ev = jl(path); meta = [e for e in ev if e["e"] == "meta"]
    chk(len(meta) == 1, f"{tag}: meta count"); m = meta[0]
    chk(m["tag"] == tag and m["policy"] == policy, f"{tag}: tag/policy in meta")
    chk(m["cfg"] == cfg, f"{tag}: cfg differs from planned cfg")
    chk(not m["exclusive"].get("foreign_idle") and m["exclusive"].get("waited_s", 0) == 0, f"{tag}: foreign activity {m['exclusive']}")
    H = cfg["horizon_s"]
    chk(stream_ok(path, L.make_stream(cfg["T_I"], H, seed, test, theta)), f"{tag}: stream not the planned seed {seed}")
    cr = [e for e in ev if e["e"] == "corunner"]
    chk((cr[0]["window"] == list(corunner)) if corunner else not cr, f"{tag}: corunner {cr}")
    segs = [e for e in ev if e["e"] == "seg"]
    br = sorted(e["id"] for e in segs if e["kind"] == "brake")
    nbr = math.ceil(H / cfg["brake_period"] - 1e-9)
    chk(br == list(range(nbr)), f"{tag}: brake ids {len(br)} vs expected {nbr} (unfinished job would hide a miss)")
    nf = len(L.make_stream(cfg["T_I"], H, seed, test, theta))
    fs = sorted(e["id"] for e in segs if e["kind"] == "fast")
    chk(fs == list(range(nf)), f"{tag}: fast ids {len(fs)} vs {nf}")
    miss = sum(1 for e in segs if e["kind"] in ("brake", "fast") and e["end"] > e["dl"] + 1e-6)
    chk(miss == sum(1 for e in segs if e.get("miss")), f"{tag}: miss flag vs recount")
    bound = {"brake": cfg["C_brake"], "fast": cfg["C_fast"], "chunk": cfg["qbar"]}
    over = {kd: sum(1 for e in segs if e["kind"] == kd and e["dur"] > bound[kd]) for kd in bound}
    chk(over == {kd: sum(1 for e in segs if e["kind"] == kd and e.get("over")) for kd in bound}, f"{tag}: over flag vs recount {over}")
    r = rows[tag]
    chk((int(r["misses"]), int(r["over_brake"]), int(r["over_fast"]), int(r["over_chunk"])) == (miss, over["brake"], over["fast"], over["chunk"]),
        f"{tag}: CSV vs recount")
    # segments never overlap (one accelerator, non-preemptive)
    ss = sorted((e["start"], e["end"]) for e in segs)
    chk(all(a[1] <= b[0] + 1e-6 for a, b in zip(ss, ss[1:])), f"{tag}: overlapping segments")
    safe = [e["t"] for e in ev if e["e"] == "safe_enter"]
    trig = [e["t"] for e in ev if e["e"] == "overrun_trigger"]
    if policy != "hfb_safe":
        chk(not safe, f"{tag}: safe mode in {policy}")
    else:
        hold = cfg["safe_hold"]
        bad = [e for e in segs if e["kind"] == "chunk" and any(t <= e["start"] < t + hold for t in trig) and e.get("pos", 0) == 0]
        chk(not bad, f"{tag}: escalation started during safe hold ({len(bad)})")
    st0 = datetime.datetime.fromisoformat(m["start"])
    tel = [e for e in ev if e["e"] == "telemetry"]
    mds = [c for t in tel for row in t["rows"] for c, p in row.get("top", []) if "mds_stores" in p]
    misst = [round(e["end"], 1) for e in segs if e.get("miss")]
    return st0, miss, over, len(safe), max(mds) if mds else 0, misst

def audit_folder_B():
    print("== load sweep", BD)
    conf = json.load(open("src/sweep_load.json")); sz = audit_sizing(BD, conf["chunk"])
    levels = json.load(open(os.path.join(BD, "levels.json")))
    cfgs = SL.level_cfgs(sz["cfg"], conf["levels"], sz["C_brake"], sz["C_fast"], sz["qbar"])
    chk(cfgs == levels, "levels.json not reproducible from sizing.json")
    for n, c in levels.items():
        chk(X.analysis.hard_test_noserver([(c["C_brake"], c["brake_deadline"], c["brake_deadline"]), (c["C_fast"], c["T_I"], c["fast_deadline"])], c["qbar"])[0], f"{n}: Theorem 1 fails")
    plan = SL.build_plan(conf, levels, False)
    order = list(csv.DictReader(l for l in open(os.path.join(BD, "run_order.csv")) if not l.startswith("#")))
    chk([(r["tag"], r["policy"], int(r["stream_seed"]), int(r["injection"])) for r in order] ==
        [(p["tag"], p["policy"], p["stream_seed"], int(p["corunner"] is not None)) for p in plan], "run_order != plan")
    files = sorted(f[4:-6] for f in os.listdir(BD) if f.startswith("run_") and f.endswith(".jsonl") and not f.startswith("run_calib_"))
    chk(files == sorted(p["tag"] for p in plan), "run files != plan")
    rows = {r["run"]: r for r in csv.DictReader(open(f"results/live3_{os.path.basename(BD)}_runs.csv"))}
    res = []
    for p in plan:
        res.append((p["tag"],) + audit_run(os.path.join(BD, f"run_{p['tag']}.jsonl"), p["cfg"], p["stream_seed"], p["corunner"], p["policy"], p["tag"], rows))
    starts = [r[1] for r in res]
    chk(starts == sorted(starts), "runs not executed in run_order order")
    gaps = [(b - a).total_seconds() for a, b in zip(starts, starts[1:])]
    print(f"  runs {len(res)}; first {starts[0]} last {starts[-1]}; gap between run starts min {min(gaps):.0f}s max {max(gaps):.0f}s")
    for r in res:
        if r[2] or sum(r[3].values()) or r[4]:
            print(f"  {r[0]:<22} misses {r[2]:>2} over {r[3]} safe {r[4]} mds_max {r[5]:.0f}% miss_t {r[6][:20]}")
    print("  mds_stores max %CPU per run: min", min(r[5] for r in res), "max", max(r[5] for r in res))
    # pairing: same seed -> same stream across policies within a level
    return sz

def audit_folder_C(szB):
    print("== chunk-size sweep", CD)
    conf = json.load(open("src/sweep_chunk.json"))
    rows = {}
    for k in conf["ks"]:
        rows.update({f"k{k}/{r['run']}": r for r in csv.DictReader(open(f"results/live3_{os.path.basename(CD)}_runs.csv")) if str(r.get("chunk")) == str(k)})
    for k in conf["ks"]:
        d = os.path.join(CD, f"k{k}"); sz = audit_sizing(d, k)
        reg = json.load(open(os.path.join(d, "region.json")))
        chk(reg == SC.region(sz, conf["region_T_I"]), f"k{k}: region.json not reproducible")
        plan = SC.build_plan(conf, k, sz["cfg"], False)
        order = list(csv.DictReader(l for l in open(os.path.join(d, "run_order.csv")) if not l.startswith("#")))
        chk([r["tag"] for r in order] == [p["tag"] for p in plan], f"k{k}: run_order")
        rr = {p["tag"]: rows[f"k{k}/{p['tag']}"] for p in plan}
        for p in plan:
            out = audit_run(os.path.join(d, f"run_{p['tag']}.jsonl"), p["cfg"], p["stream_seed"], None, p["policy"], p["tag"], rr)
            print(f"  k={k:<2} {p['tag']} start {out[0]} misses {out[1]} over {out[2]} safe {out[3]}")
        print(f"  k={k}: C_B {sz['C_brake']} C_F {sz['C_fast']} qbar {sz['qbar']} nhat {sz['nhat']} sized {sz['sized'].get('brake_deadline')}")
        if k == 8:
            print(f"  k=8 independent calibrations: load sweep C_B {szB['C_brake']} C_F {szB['C_fast']} qbar {szB['qbar']} nhat {szB['nhat']}")

szB = audit_folder_B()
audit_folder_C(szB)
print("\nRESULT:", "ALL CHECKS PASSED" if not FAIL else f"{len(FAIL)} FAILURES")
sys.exit(1 if FAIL else 0)
