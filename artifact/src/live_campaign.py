"""Revision-2 LIVE campaign (part of `make traces`). Phases (each cached; re-running skips finished phases):
  A  chunked re-measurement of every uncertain item under the executor's chunked generation (N, label, confidence)
  B  label-only 14B variant on every uncertain item
  C  in-situ calibration runs (dispatcher context, provisional config) -> execution-time bounds per segment kind
  D  configuration sizing so that the Theorem-1 test passes with the in-situ bounds
  E  repeated randomized campaign: 5 runs x {fifo, edf, mean, hfb, dia}, 120 s each, with telemetry
  F  injected interference: rogue co-runner on the 14B model during [40 s, 80 s] for dia, dia_nosafe, hfb
Exclusive-access protocol: creates papers/.p3-timing-in-progress, waits until no foreign Ollama model is being
used, re-checks before every run, and removes the marker at the end."""
import json, os, sys, time, random, math, statistics as st, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import llm, stats, analysis
from prototype import Run, ollama_ps, OURS, LARGE, FAST, BRAKE

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TR = os.path.join(ROOT, "results/traces"); LV = os.environ.get("P3_LV", os.path.join(TR, "live2")); os.makedirs(LV, exist_ok=True)
MARK = os.environ.get("P3_MARK", os.path.join(os.path.dirname(os.path.dirname(ROOT)), ".p3-timing-in-progress"))
HZ = float(os.environ.get("P3_H", "120"))
B = json.load(open(os.path.join(ROOT, "src/base_config.json")))
ITEMS = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(ROOT, "data/hwu_sample.jsonl"))}
FASTTR = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(TR, "fast_qwen2.5_3b-instruct.jsonl"))}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def split():
    ids = sorted(FASTTR); rng = random.Random(B["split_seed"]); rng.shuffle(ids); n = len(ids)
    return ids[: n // 6], ids[n // 6: n // 3], ids[n // 3:]


def theta_from(calA):
    for t in sorted({FASTTR[i]["conf"] for i in calA}):
        acc = [FASTTR[i] for i in calA if FASTTR[i]["conf"] >= t]
        if acc and sum(x["pred"] == x["label"] for x in acc) / len(acc) >= B["precision_target"]:
            return t
    return 1.0


def wait_exclusive(tag):
    """Wait until no foreign Ollama model has been used for 30 s (keep-alive expiry not refreshed)."""
    open(MARK, "w").write(f"P3 timing {time.strftime('%Y-%m-%dT%H:%M:%S')} {tag}\n")
    last, quiet_since, waited = None, None, 0
    while True:
        ps = ollama_ps() or []
        foreign = sorted((n, e) for n, e in ps if n not in OURS)
        if foreign != last:
            quiet_since = time.time(); last = foreign
        if not foreign or time.time() - quiet_since >= 30:
            if waited:
                log("exclusive after", waited, "s; foreign (idle):", foreign)
            return {"foreign_idle": foreign, "waited_s": waited}
        time.sleep(5); waited += 5
        if waited % 60 == 0:
            log("waiting for foreign Ollama activity to stop:", foreign)


def chunked_measure(text, k):
    result = llm.chunked_large(LARGE, text, chunk=k, logprobs=True)
    out, durs, total = result["response"], result["chunks"], result["gen_tokens"]
    toks = [(e["token"], e["logprob"]) for e in result["logprobs"]]
    # confidence of the final label: tokens after the last 'Answer:' up to newline
    s, lp, conf = "", [], None
    joined = "".join(t for t, _ in toks); idx = joined.lower().rfind("answer:")
    if idx >= 0:
        pos = 0
        for t, l in toks:
            if pos >= idx + len("answer:") and t.strip():
                if "\n" in t: break
                lp.append(l)
            pos += len(t)
        conf = math.exp(sum(lp)) if lp else None
    return {"N": len(durs), "chunks": durs, "pred": llm.parse_label(out), "conf": conf, "tokens": total, "text": out, "generation_contract": llm.GENERATION_CONTRACT, "stop_reason": result["stop_reason"]}


def phase_A(unc):
    fn = os.path.join(LV, "chunked_all.jsonl")
    if os.path.exists(fn):
        rows = [json.loads(l) for l in open(fn)]
        if any(r.get("generation_contract") != llm.GENERATION_CONTRACT for r in rows):
            raise ValueError("historical calibration: set P3_LV to a fresh directory for v3")
        return
    log("A: chunked re-measurement of", len(unc), "uncertain items")
    rows = []
    for i in unc:
        r = chunked_measure(ITEMS[i]["text"], B["chunk"]); r.update(id=i, label=ITEMS[i]["label"]); rows.append(r)
    with open(fn, "w") as f:
        for r in rows: f.write(json.dumps(r) + "\n")


def phase_B(unc):
    fn = os.path.join(LV, "labelonly.jsonl")
    if os.path.exists(fn): return
    log("B: label-only 14B on", len(unc), "items")
    rows = []
    for i in unc:
        r = llm.call(LARGE, llm.SYS_FAST, ITEMS[i]["text"], 6, logprobs=True, keep_alive="60m"); r.update(id=i, label=ITEMS[i]["label"]); rows.append(r)
    with open(fn, "w") as f:
        for r in rows: f.write(json.dumps(r) + "\n")


def make_stream(T_I, H, seed, test, theta):
    U = [i for i in test if FASTTR[i]["conf"] < theta]
    r = random.Random(seed); s = []; t = 1.0
    while t < H - 5:
        burst = 20.0 <= (t % 50.0) < 37.0
        s.append((round(t, 4), r.choice(U) if burst else r.choice(test))); t += T_I * (1 + r.random() * B["jitter"])
    return s


def run_policy(pol, cfg, stream_ids, tag, corunner=None):
    fn = os.path.join(LV, f"run_{tag}.jsonl")
    if os.path.exists(fn):
        events = [json.loads(l) for l in open(fn)]
        meta = next((e for e in events if e.get("e") == "meta"), {})
        if meta.get("generation_contract") != llm.GENERATION_CONTRACT:
            raise ValueError("historical live run: use a fresh v3 output directory")
        return
    ex = wait_exclusive(tag)
    warm(); ex["loaded_after_warmup"] = ollama_ps()
    stream = [(ta, ITEMS[i]) for ta, i in stream_ids]
    t0 = time.strftime("%Y-%m-%dT%H:%M:%S")
    lg = Run(pol, stream, cfg, corunner=corunner).go()
    lg.append({"e": "meta", "policy": pol, "tag": tag, "start": t0, "exclusive": ex, "cfg": cfg, "generation_contract": llm.GENERATION_CONTRACT, "t": 0})
    with open(fn + ".tmp", "w") as f:  # atomic: a crash never leaves a partial run file that resume would skip
        for e in lg: f.write(json.dumps(e) + "\n")
    os.replace(fn + ".tmp", fn)
    segs = [e for e in lg if e.get("e") == "seg"]; com = [e for e in lg if e.get("e") == "commit"]
    log(tag, "misses", sum(1 for s in segs if s.get("miss")), "over", sum(1 for s in segs if s.get("over")),
        "useful", sum(1 for c in com if c["src"] != "fallback" and c["pred"] == c["label"]), "fb", sum(1 for c in com if c["src"] == "fallback"))


def size_config(Cb, Cf, qb, nhat):
    """Grid search: shortest brake deadline, then shortest decision deadline, then shortest job period, then the
    largest U_s <= 0.5, such that the Theorem-1 test passes AND an idle server can admit an nhat-chunk escalation."""
    best = None
    for D in (6.0, 7.0, 8.0):
        for T_I in (1.0, 1.25, 1.5):
            for DB in (1.5, 2.0, 2.5, 3.0, 4.0):
                for DF in (2.0, 3.0):
                    if DF < T_I: continue
                    for m in (2, 1):
                        Q = round(m * qb + 0.005, 3)
                        for P10 in range(int(Q / 0.5 * 100) + 1, int(Q / 0.15 * 100) + 1, 5):
                            P = P10 / 100; Us = Q / P
                            if math.ceil(nhat / m) * P > D - 0.05 - Cf: break
                            ok, slack, _ = analysis.hard_test([(Cb, DB, DB), (Cf, T_I, DF)], Q, P, qb)
                            if not ok: continue
                            key = (DB, D, T_I, -Us, -m)
                            if best is None or key < best[0]:
                                best = (key, {"T_I": T_I, "brake_period": DB, "brake_deadline": DB, "fast_deadline": DF, "decision_deadline": D,
                                              "Q": Q, "P": P, "Us": Us, "m": m, "T1_slack": slack})
                            break
    return best[1] if best else None


def diagnose_sizing(Cb, Cf, qb, nhat):
    """Exhaustive diagnostics of the unchanged grid, called only after sizing fails.

    Counts distinguish the hard sufficient test from idle promise admission.
    No deadline, bound or allowance is changed in response to failure.
    """
    counts = dict(candidates=0, hard_pass=0, admission_pass=0, joint_pass=0)
    minimum = math.inf
    for D in (6.0, 7.0, 8.0):
        for TI in (1.0, 1.25, 1.5):
            for DB in (1.5, 2.0, 2.5, 3.0, 4.0):
                for DF in (2.0, 3.0):
                    for m in (2, 1):
                        Q = round(m * qb + .005, 3)
                        for p100 in range(int(Q / .5 * 100) + 1, int(Q / .15 * 100) + 1, 5):
                            P = p100 / 100
                            service = math.ceil(nhat / m) * P
                            minimum = min(minimum, service)
                            hard = analysis.hard_test([(Cb, DB, DB), (Cf, TI, DF)], Q, P, qb)[0]
                            admission = service <= D - .05 - Cf
                            counts['candidates'] += 1
                            counts['hard_pass'] += int(hard)
                            counts['admission_pass'] += int(admission)
                            counts['joint_pass'] += int(hard and admission)
    return dict(counts, min_idle_service_bound=minimum, max_available=8 - .05 - Cf,
                C_brake=Cb, C_fast=Cf, qbar=qb, nhat=nhat)


def warm():
    for m in (BRAKE, FAST, LARGE):
        llm.call(m, llm.SYS_FAST, "warm up", 2, keep_alive="60m")
    llm.call(FAST, llm.SYS_FAST, "warm up", 2, keep_alive="60m")


def main():
    calA, calB, test = split(); theta = theta_from(calA)
    unc = sorted(i for i in FASTTR if FASTTR[i]["conf"] < theta)
    wait_exclusive("start")
    for m in (FAST, LARGE, BRAKE):
        llm.call(m, llm.SYS_FAST, "warm up", 2, keep_alive="60m")
    if os.environ.get("P3_MOCK_UNC"): unc = unc[: int(os.environ["P3_MOCK_UNC"])]
    phase_A(unc); phase_B(unc)
    ch = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(LV, "chunked_all.jsonl"))}
    cnts = sorted(ch[i]["N"] for i in calA if i in ch)
    r = stats.tolerance_rank(len(cnts), B["allow_beta"], B["delta"] / 2); nhat = cnts[r - 1] if r else cnts[-1]
    p_hat = sum(1 for i in calA if FASTTR[i]["conf"] < theta) / len(calA)
    # ---- C: in-situ calibration with the provisional (round-1) configuration
    prov = {k: B[k] for k in ("brake_period", "brake_deadline", "T_I", "fast_deadline", "decision_deadline", "commit_margin", "Q", "P", "chunk", "jitter")}
    prov.update(generation_contract=llm.GENERATION_CONTRACT, theta=theta, qbar=0.629, C_brake=10.0, C_fast=10.0, allow_chunks=nhat, chunk_med=0.30, horizon_s=HZ, p_hat=p_hat,
                cusum_p0=1 - B["allow_beta"], cusum_p1=3 * (1 - B["allow_beta"]), cusum_h=B["cusum_h"], safe_hold=B["safe_hold"])
    cal_stream = make_stream(prov["T_I"], HZ, 991, test, theta)
    for pol in ("dia", "edf", "fifo"):
        run_policy(pol, prov, cal_stream, f"calib_{pol}")
    segs = [json.loads(l) for p in ("dia", "edf", "fifo") for l in open(os.path.join(LV, f"run_calib_{p}.jsonl"))]
    segs = [e for e in segs if e.get("e") == "seg"]
    mx = {k: max(e["dur"] for e in segs if e["kind"] == k) for k in ("brake", "fast", "chunk")}
    M = B["insitu_margin"]
    Cb, Cf, qb = round(mx["brake"] * M, 3), round(mx["fast"] * M, 3), round(mx["chunk"] * M, 3)
    chunk_med = st.median(e["dur"] for e in segs if e["kind"] == "chunk")
    ok_old = analysis.hard_test([(Cb, B["brake_period"], B["brake_deadline"]), (Cf, B["T_I"], B["fast_deadline"])], B["Q"], B["P"], qb)
    sized = size_config(Cb, Cf, qb, nhat)
    cfg = dict(prov); cfg.update(sized); cfg.update(C_brake=Cb, C_fast=Cf, qbar=qb, chunk_med=chunk_med)
    json.dump({"insitu_max": mx, "margin": M, "C_brake": Cb, "C_fast": Cf, "qbar": qb, "chunk_med": chunk_med, "nhat": nhat,
               "round1_config_T1_ok": ok_old[0], "round1_config_T1_slack": ok_old[1], "sized": sized, "cfg": cfg},
              open(os.path.join(LV, "sizing.json"), "w"), indent=1)
    log("D: in-situ bounds", Cb, Cf, qb, "round-1 config passes T1:", ok_old[0], "sized:", sized)
    # ---- E: randomized repeated campaign
    pols = ["fifo", "edf", "mean", "hfb", "dia"]
    order = [(p, k) for k in range(B["live_reps"]) for p in pols]
    random.Random(2027).shuffle(order)
    for idx, (p, k) in enumerate(order):
        stream = make_stream(cfg["T_I"], HZ, 100 + k, test, theta)
        run_policy(p, cfg, stream, f"camp_{p}_{k}")
    # ---- F: injected interference (rogue co-runner on the 14B model during [40, 80] s)
    stream = make_stream(cfg["T_I"], HZ, 500, test, theta)
    for p in ("dia", "dia_nosafe", "hfb"):
        run_policy(p, cfg, stream, f"inj_{p}", corunner=(HZ / 3, 2 * HZ / 3))
    os.remove(MARK); log("done; marker removed")


if __name__ == "__main__":
    try:
        main()
    finally:
        if os.path.exists(MARK):
            os.remove(MARK)
