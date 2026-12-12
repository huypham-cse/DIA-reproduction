"""Shared helpers for the new live experiments (PLAN.md tasks A19-A21; MANIFEST.md sections 2-3).

Reuses live_campaign.py unchanged in substance: same item split, threshold, streams, exclusive-access marker,
warm-up, calibration policies (dia, edf, fifo) and in-situ margin. Each machine is calibrated on its own and
writes only below results/traces/live3/<member>-<machine-id>/ (never live2/).
"""
import json, math, os, random, re, statistics as st, sys, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analysis, llm, stats
import live_campaign as L
import collect_traces
from prototype import FAST, LARGE, BRAKE

OUT_ROOT = os.path.join(L.TR, "live3")
SANITY = {"horizon_s": 30.0, "n_unc": 10, "reps": 1}  # smoke test only; never reported as results
MODELS = (BRAKE, FAST, LARGE)  # the dispatcher uses exactly these three tags


def check_id(machine_id):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,40}", machine_id or ""):
        raise SystemExit("--machine-id must be 1-41 characters [A-Za-z0-9_.-], e.g. mac-m3max-lab1")


def out_dir(member, machine_id, sanity):
    check_id(machine_id)
    d = os.path.join(OUT_ROOT, "_sanity" if sanity else "", f"{member}-{machine_id}")
    os.makedirs(d, exist_ok=True)
    return d


def _get(path):
    return json.loads(urllib.request.urlopen(llm.HOST + path, timeout=10).read())


def record_env(out, extra=None):
    """env.json: OS, CPU/GPU, memory, Ollama version, and digest + quantisation of every model the dispatcher uses."""
    fn = os.path.join(out, "env.json")
    e = collect_traces.env()
    e["ollama_version"] = _get("/api/version")["version"]
    tags = {m["name"]: m for m in _get("/api/tags").get("models", [])}
    e["models"] = {}
    for m in MODELS:
        if m not in tags:
            raise SystemExit(f"model {m} is not installed: run `ollama pull {m}` first (see RUNNING.md)")
        show = llm._post("/api/show", {"model": m}, timeout=60)
        det = show.get("details", {})
        e["models"][m] = {"digest": tags[m].get("digest"), "size_bytes": tags[m].get("size"),
                          "quantization": det.get("quantization_level"), "parameter_size": det.get("parameter_size"),
                          "family": det.get("family")}
    e["python"] = sys.version.split()[0]
    e.update(extra or {})
    hist = json.load(open(fn)) if os.path.exists(fn) else []
    hist = hist if isinstance(hist, list) else [hist]
    hist.append(e)  # one entry per (re)start, so a resumed session keeps the earlier record
    json.dump(hist, open(fn, "w"), indent=1)
    return e


def split_and_theta():
    calA, calB, test = L.split()
    theta = L.theta_from(calA)
    unc = sorted(i for i in L.FASTTR if L.FASTTR[i]["conf"] < theta)
    return calA, test, theta, unc


def measure_chunks(out, unc, k):
    """Chunked re-measurement of the uncertain items with chunk size k (live_campaign phase A, any k)."""
    fn = os.path.join(out, "chunked_all.jsonl")
    if os.path.exists(fn):
        rows = [json.loads(l) for l in open(fn)]
        if any(r.get("generation_contract") != L.llm.GENERATION_CONTRACT for r in rows):
            raise ValueError("historical calibration: use a fresh output directory for v3")
        return {r["id"]: r for r in rows}
    L.log(f"chunked re-measurement of {len(unc)} uncertain items, k={k}")
    rows = []
    for i in unc:
        r = L.chunked_measure(L.ITEMS[i]["text"], k); r.update(id=i, label=L.ITEMS[i]["label"], k=k); rows.append(r)
    with open(fn + ".tmp", "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    os.replace(fn + ".tmp", fn)
    return {r["id"]: r for r in rows}


def nhat_from(ch, calA):
    cnts = sorted(ch[i]["N"] for i in calA if i in ch)
    if not cnts:
        raise SystemExit("no calibration-A item among the measured uncertain items; cannot calibrate n_hat")
    r = stats.tolerance_rank(len(cnts), L.B["allow_beta"], L.B["delta"] / 2)
    return cnts[r - 1] if r else cnts[-1]


def calibrate(out, k, unc, calA, test, theta, horizon, sizing_role="promise"):
    """In-dispatcher calibration exactly as live_campaign phases A, C and D, for chunk size k, on THIS machine.
    Returns measured bounds and writes sizing.json. The default promise role preserves
    historical sizing. measurement_only defers configuration to a no-server plan;
    its cfg is a template, not a certified evaluation configuration."""
    if sizing_role not in ("promise", "measurement_only"):
        raise ValueError("Unknown calibration sizing role")
    fn = os.path.join(out, "sizing.json")
    if os.path.exists(fn):
        saved = json.load(open(fn))
        if saved.get("cfg", {}).get("generation_contract") != L.llm.GENERATION_CONTRACT:
            raise ValueError("historical sizing: use a fresh v3 output directory")
        if saved.get("sizing_role", "promise") != sizing_role:
            raise ValueError("Calibration sizing role changed: use a fresh session")
        return saved
    L.LV = out
    ch = measure_chunks(out, unc, k)
    nhat = nhat_from(ch, calA)
    p_hat = sum(1 for i in calA if L.FASTTR[i]["conf"] < theta) / len(calA)
    B = L.B
    prov = {x: B[x] for x in ("brake_period", "brake_deadline", "T_I", "fast_deadline", "decision_deadline", "commit_margin", "Q", "P", "jitter")}
    prov.update(generation_contract=L.llm.GENERATION_CONTRACT, chunk=k, theta=theta, qbar=0.629, C_brake=10.0, C_fast=10.0, allow_chunks=nhat, chunk_med=0.30, horizon_s=horizon,
                p_hat=p_hat, cusum_p0=1 - B["allow_beta"], cusum_p1=3 * (1 - B["allow_beta"]), cusum_h=B["cusum_h"],
                safe_hold=B["safe_hold"])
    cal_stream = L.make_stream(prov["T_I"], horizon, 991, test, theta)
    for pol in ("dia", "edf", "fifo"):
        L.run_policy(pol, prov, cal_stream, f"calib_{pol}")
    segs = [json.loads(l) for p in ("dia", "edf", "fifo") for l in open(os.path.join(out, f"run_calib_{p}.jsonl"))]
    segs = [e for e in segs if e.get("e") == "seg"]
    for kind in ("brake", "fast", "chunk"):
        if not any(e["kind"] == kind for e in segs):
            raise SystemExit(f"calibration produced no '{kind}' segment; check the Ollama models and RUNNING.md")
    mx = {kind: max(e["dur"] for e in segs if e["kind"] == kind) for kind in ("brake", "fast", "chunk")}
    M = B["insitu_margin"]
    Cb, Cf, qb = round(mx["brake"] * M, 3), round(mx["fast"] * M, 3), round(mx["chunk"] * M, 3)
    chunk_med = st.median(e["dur"] for e in segs if e["kind"] == "chunk")
    sized = L.size_config(Cb, Cf, qb, nhat) if sizing_role == "promise" else {}
    if sized is None:
        diagnosis = L.diagnose_sizing(Cb, Cf, qb, nhat)
        with open(os.path.join(out, "sizing_failure.json"), "w") as f:
            json.dump(dict(k=k, sizing_role=sizing_role, **diagnosis), f, indent=2)
        raise SystemExit(
            f"k={k}: no joint hard/admission configuration on unchanged grid; "
            f"hard_pass={diagnosis['hard_pass']}, admission_pass={diagnosis['admission_pass']}, "
            f"joint_pass={diagnosis['joint_pass']}; see sizing_failure.json")
    cfg = dict(prov); cfg.update(sized); cfg.update(C_brake=Cb, C_fast=Cf, qbar=qb, chunk_med=chunk_med)
    res = {"k": k, "sizing_role": sizing_role, "insitu_max": mx, "margin": M, "C_brake": Cb, "C_fast": Cf, "qbar": qb, "chunk_med": chunk_med, "nhat": nhat,
           "n_measured": len(ch), "sized": sized, "cfg": cfg}
    with open(fn + ".tmp", "w") as f:
        json.dump(res, f, indent=1)
    os.replace(fn + ".tmp", fn)
    L.log("in-situ bounds", Cb, Cf, qb, "nhat", nhat, "sized", sized)
    return res


def min_brake_deadline(Cb, Cf, qb, T_I, DF):
    """Shortest brake deadline (0.05 s grid from 0.05 s, D_B = T_B) passing Theorem 1 without the server (default DIA /
    Hard-first BG). The grid starts low so that faster hardware than the original M5 Max still gets tight levels."""
    for db20 in range(1, 800):
        DB = round(db20 * 0.05, 2)
        if analysis.hard_test_noserver([(Cb, DB, DB), (Cf, T_I, DF)], qb)[0]:
            return DB
    return None


def write_order(out, plan, seed):
    with open(os.path.join(out, "run_order.csv"), "w") as f:
        f.write(f"# order seed {seed}\nidx,tag,policy,stream_seed,injection\n")
        for i, r in enumerate(plan):
            f.write(f"{i},{r['tag']},{r['policy']},{r['stream_seed']},{int(r['corunner'] is not None)}\n")


def ensure_incidents(out, member):
    fn = os.path.join(out, "incidents.md")
    if not os.path.exists(fn):
        open(fn, "w").write(f"# Incident log ({member})\n\nOne line per event: time, run tag, what happened, action taken.\n"
                            "Keep affected runs; never delete them.\n\n| time | run tag | event | action |\n|---|---|---|---|\n")


def run_plan(out, plan, seed, theta, test, horizon):
    """Execute the randomised plan. Completed runs (run_<tag>.jsonl present) are skipped, so a restart resumes."""
    L.LV = out
    write_order(out, plan, seed)
    todo = [r for r in plan if not os.path.exists(os.path.join(out, f"run_{r['tag']}.jsonl"))]
    L.log(f"{len(plan) - len(todo)} of {len(plan)} runs already complete; {len(todo)} to go")
    for n, r in enumerate(todo):
        stream = L.make_stream(r["cfg"]["T_I"], horizon, r["stream_seed"], test, theta)
        L.log(f"[{n + 1}/{len(todo)}] {r['tag']} ({r['policy']})")
        L.run_policy(r["policy"], r["cfg"], stream, r["tag"], corunner=r["corunner"])


def shuffled(plan, seed):
    plan = list(plan)
    random.Random(seed).shuffle(plan)
    return plan


def guard_marker():
    """Remove the exclusive-access marker on exit, as live_campaign/live_round3 do."""
    if os.path.exists(L.MARK):
        os.remove(L.MARK)
