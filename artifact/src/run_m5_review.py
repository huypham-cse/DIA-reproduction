"""Supplemental matched-v3 M5 campaign (29 live runs). --plan-only and tests never call Ollama."""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import random
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = "chunk-v3-cap80-answer-eos"
KS = (4, 8, 16)
SERVICE_REPS = 5
CHUNK_REPS = 2
INJECTION_REPS = 3
EVALUATION_RUNS = 20
CALIBRATION_RUNS = 9
HORIZON = 120.0
ORDER_SEED = 20261210
PROFILE = "supplemental-m5-review-v3-role-sizing"

def save(path, data):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)

def jl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()]

def write_jsonl(path, rows):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        for row in rows: f.write(json.dumps(row) + "\n")
    tmp.replace(path)

def make_stream(test, cfg, seed, kind):
    """IID for promises/chunk comparison; historical burst construction for load/injection."""
    rng = random.Random(seed); t = 1.0; stream = []
    ids = list(test)
    uncertain = cfg.get("stream_uncertain_ids", [])
    if kind == "burst" and not uncertain:
        raise ValueError("No uncertain test inputs for the burst/load population")
    while t < cfg["horizon_s"] - 5:
        pool = uncertain if kind == "burst" and 20 <= t % 50 < 37 else ids
        stream.append((round(t, 4), rng.choice(pool)))
        t += cfg["T_I"] * (1 + rng.random() * cfg["jitter"])
    return stream

def build_plan(calibrations, hard_test, hard_test_noserver, min_deadline):
    """Plans only: no files, network, inference or data-dependent result selection."""
    plan = []
    def add(group, k, rep, policy, cfg, seed, kind, injection=None):
        plan.append(dict(tag=f"{group}_k{k}_{policy}_{rep}", group=group, k=k,
            repetition=rep, policy=policy, cfg=dict(cfg), stream_seed=seed,
            stream_kind=kind, corunner=injection))
    cfg = calibrations[8]["cfg"]
    tasks = [(cfg["C_brake"], cfg["brake_period"], cfg["brake_deadline"]),
             (cfg["C_fast"], cfg["T_I"], cfg["fast_deadline"])]
    if not hard_test(tasks, cfg["Q"], cfg["P"], cfg["qbar"])[0]:
        raise ValueError("k=8: sized promise configuration fails sufficient test")
    if math.ceil(cfg["allow_chunks"] / cfg["m"]) * cfg["P"] > cfg["decision_deadline"] - cfg["commit_margin"] - cfg["C_fast"]:
        raise ValueError("k=8: sized promise configuration fails idle admission gate")
    for rep in range(SERVICE_REPS):
        add("service", 8, rep, "dia", cfg, 100+rep, "iid")

    # A separate common hard configuration isolates chunk-size comparisons.
    # This comparison is separate from the five k=8 promise-service runs above.
    DF = cfg["fast_deadline"]  # anchor shared deadlines to the sole promise-service configuration
    minima = [min_deadline(calibrations[k]["C_brake"], calibrations[k]["C_fast"],
                           calibrations[k]["qbar"], 1.5, DF) for k in KS]
    if any(x is None for x in minima): raise ValueError("No common chunk-comparison deadline on the grid")
    DB = max(1.5, *minima)
    decision = cfg["decision_deadline"]
    for k in KS:
        cfg = dict(calibrations[k]["cfg"])
        cfg.update(T_I=1.5, brake_period=DB, brake_deadline=DB,
                   fast_deadline=DF, decision_deadline=decision)
        tasks = [(cfg["C_brake"], DB, DB), (cfg["C_fast"], 1.5, DF)]
        if not hard_test_noserver(tasks, cfg["qbar"])[0]:
            raise ValueError(f"k={k}: common chunk configuration fails sufficient test")
        for rep in range(CHUNK_REPS): add("chunk_common", k, rep, "hfb_safe", cfg, 200+rep, "iid")

    cfg8 = calibrations[8]["cfg"]
    dmin = min_deadline(cfg8["C_brake"], cfg8["C_fast"], cfg8["qbar"], .75, cfg8["fast_deadline"])
    if dmin is None: raise ValueError("L4: no grid deadline passes sufficient test")
    cfg = dict(cfg8)
    cfg.update(T_I=.75, brake_period=dmin, brake_deadline=dmin,
               level="L4", analytic_DB_min=dmin, slack_factor=1)
    for rep in range(INJECTION_REPS):
        for policy in ("hfb_safe", "hfb", "fast_only"):
            add("inject_L4",8,rep,policy,cfg,500+rep,"burst",[40.0,80.0])
    random.Random(ORDER_SEED).shuffle(plan)
    validate_plan(plan)
    return plan

def validate_plan(plan):
    """Reject old full-campaign or altered inventories instead of relabelling them."""
    if len(plan)!=EVALUATION_RUNS or len({r["tag"] for r in plan})!=EVALUATION_RUNS:
        raise ValueError("Expected exactly 20 distinct supplemental evaluation runs")
    if {r["group"] for r in plan}!={"service","chunk_common","inject_L4"}:
        raise ValueError("Supplemental plan must not include nominal load sweeps")
    service=[r for r in plan if r["group"]=="service"]
    if len(service)!=SERVICE_REPS or {(r["k"],r["policy"],r["repetition"]) for r in service}!={(8,"dia",i) for i in range(SERVICE_REPS)}:
        raise ValueError("Expected five k=8 DIA+G service runs")
    chunks=[r for r in plan if r["group"]=="chunk_common"]
    if len(chunks)!=6 or {(r["k"],r["policy"],r["repetition"]) for r in chunks}!={(k,"hfb_safe",i) for k in KS for i in range(CHUNK_REPS)}:
        raise ValueError("Expected two default-DIA chunk comparison runs per k")
    for field in ("T_I","brake_period","brake_deadline","fast_deadline","decision_deadline"):
        if len({r["cfg"][field] for r in chunks})!=1:
            raise ValueError("Chunk comparison must hold timing configuration fixed")
    injection=[r for r in plan if r["group"]=="inject_L4"]
    if len(injection)!=9:raise ValueError("Expected three injection triplets")
    for rep in range(INJECTION_REPS):
        group=[r for r in injection if r["repetition"]==rep]
        if len(group)!=3 or {r["policy"] for r in group}!={"hfb_safe","hfb","fast_only"}:
            raise ValueError("Incomplete injection triplet")
        if any(r["k"]!=8 or r["cfg"]!=group[0]["cfg"] or r["stream_seed"]!=500+rep or r["stream_kind"]!="burst" or r["corunner"]!=[40.,80.] for r in group):
            raise ValueError("Injection triplet configuration/stream/window mismatch")

def verify_run(path, entry, stream):
    """Independent structural checks; deadline misses/overruns never cause rejection."""
    import stats
    rows = jl(path)
    metas = [r for r in rows if r.get("e") == "meta"]
    if len(metas) != 1: raise ValueError(f"{path}: missing/duplicate metadata")
    meta = metas[0]; cfg = entry["cfg"]
    if meta.get("generation_contract") != CONTRACT or meta["policy"] != entry["policy"] or meta["cfg"] != cfg:
        raise ValueError(f"{path}: configuration/version mismatch")
    commits = [r for r in rows if r.get("e") == "commit"]
    segs = [r for r in rows if r.get("e") == "seg"]
    brake = [r for r in segs if r["kind"] == "brake"]
    fast = [r for r in segs if r["kind"] == "fast"]
    expected_b = sum(k*cfg["brake_period"] < cfg["horizon_s"] for k in range(math.ceil(cfg["horizon_s"]/cfg["brake_period"])+1))
    def exact_ids(events, field, count):
        return len(events)==count and {r[field] for r in events}==set(range(count))
    if not exact_ids(commits,"job",len(stream)) or not exact_ids(fast,"id",len(stream)) or not exact_ids(brake,"id",expected_b):
        raise ValueError(f"{path}: incomplete/duplicate hard jobs or commits; retain and report")
    for segment in fast:
        t,item = stream[segment["id"]]
        if abs(segment["rel"]-t)>1e-8 or segment["item"] != item:
            raise ValueError(f"{path}: actual input stream differs from plan")
    chunks = [r for r in segs if r["kind"]=="chunk"]
    if any(r.get("generation_contract")!=CONTRACT or not 0<=r.get("gen_tokens",-1)<=80 for r in chunks):
        raise ValueError(f"{path}: mismatched chunk contract or token cap")
    cr = [r for r in rows if r.get("e")=="corunner"]
    if entry["corunner"] is None:
        if cr: raise ValueError(f"{path}: unexpected injection")
    elif len(cr)!=1 or cr[0]["window"]!=list(entry["corunner"]) or cr[0]["calls"]<=0:
        raise ValueError(f"{path}: missing/incorrect injection; retain failed attempt")
    tel = [r for r in rows if r.get("e")=="telemetry"]
    if len(tel)!=1 or not tel[0].get("rows"): raise ValueError(f"{path}: telemetry missing")
    admitted = {r["job"] for r in rows if r.get("e")=="admit"}
    correct = sum(r["job"] in admitted and r["src"]=="large" and r["pred"]==r["label"] for r in commits)
    rb = [r["end"]-r["rel"] for r in brake]
    useful = sum(r["src"]!="fallback" and r["pred"]==r["label"] for r in commits)
    wrong = sum(r["src"]!="fallback" and r["pred"]!=r["label"] for r in commits)
    loads = [r["load1"] for r in tel[0]["rows"] if isinstance(r.get("load1"),(int,float))]
    gpus = [r["gpu"] for r in tel[0]["rows"] if isinstance(r.get("gpu"),(int,float))]
    return dict(run=entry["tag"], group=entry["group"], k=entry["k"], policy=entry["policy"],
        repetition=entry["repetition"], stream_seed=entry["stream_seed"], jobs=len(stream), brake_jobs=len(brake),
        T_I=cfg["T_I"], brake_deadline=cfg["brake_deadline"], fast_deadline=cfg["fast_deadline"],
        decision_deadline=cfg["decision_deadline"], miss_brake=sum(bool(r.get("miss")) for r in brake),
        miss_fast=sum(bool(r.get("miss")) for r in fast), useful_correct=useful, wrong=wrong,
        fallback=sum(r["src"]=="fallback" for r in commits), admitted=len(admitted), promised_kept_correct=correct,
        promised_kept_correct_rate=correct/len(admitted) if admitted else "",
        overrun_segments=sum(bool(r.get("over")) for r in segs), safe_entries=sum(r.get("e")=="safe_enter" for r in rows),
        brake_p99=stats.empirical_quantile(rb,.99),brake_max=max(rb),
        corunner_calls=cr[0]["calls"] if cr else 0,
        load1_mean=sum(loads)/len(loads) if loads else "", gpu_mean=sum(gpus)/len(gpus) if gpus else "")

def audited_policy(L, prototype, original, policy, cfg, stream, tag, corunner=None):
    """Keep executor semantics, surface worker failures, and drain injection before another run."""
    path = Path(L.LV)/f"run_{tag}.jsonl"
    audit = Path(L.LV)/f"audit_{tag}.json"
    if path.exists():
        if not audit.exists() or not json.loads(audit.read_text())["workers_finished"]:
            raise RuntimeError(f"{tag}: raw log exists without a successful worker audit; retain it and report")
        return original(policy,cfg,stream,tag,corunner=corunner)
    previous_hook, previous_cr = threading.excepthook, prototype.CoRunner
    errors, clients = [], []
    class TrackedCoRunner(previous_cr):
        def __init__(self,*args,**kwargs):
            super().__init__(*args,**kwargs); clients.append(self)
    def hook(args):
        errors.append(f"{args.thread.name}: {args.exc_type.__name__}: {args.exc_value}")
        previous_hook(args)
    threading.excepthook = hook; prototype.CoRunner = TrackedCoRunner
    try:
        original(policy,cfg,stream,tag,corunner=corunner)
        for client in clients: client.join(timeout=120)
        finished = not errors and all(not client.is_alive() for client in clients)
        save(audit,dict(workers_finished=finished, errors=errors,
            final_corunner_calls=[c.calls for c in clients], observed_at=time.strftime("%Y-%m-%dT%H:%M:%S%z")))
        if not finished: raise RuntimeError(f"{tag}: worker failure or unfinished co-runner; retain data and stop")
    finally:
        threading.excepthook=previous_hook; prototype.CoRunner=previous_cr

def collect_items(out, category, ids, measure):
    """One atomic checkpoint per measured input; resume without repeating completed measurements."""
    rows=[]
    for pos,i in enumerate(ids,1):
        path=out/"item_checkpoints"/category/f"{i}.json"
        if path.exists(): row=json.loads(path.read_text())
        else:
            row=measure(i); save(path,row)
        if row["id"]!=i: raise ValueError("Checkpoint item id mismatch")
        rows.append(row)
        if pos%50==0 or pos==len(ids): print(f"{category}: {pos}/{len(ids)}",flush=True)
    return rows

def verify_inputs(out):
    """Check the fresh fast population and matched uncertain-only chunk calibration."""
    fast=jl(out/"fast_fresh.jsonl")
    expected={r["id"] for r in jl(ROOT/"data/hwu_sample.jsonl")}
    if len(fast)!=len(expected) or {r["id"] for r in fast}!=expected:
        raise ValueError("Incomplete fresh fast dataset")
    split=json.loads((out/"splits.json").read_text())
    uncertain=set(split["uncertain"])
    if not uncertain or not uncertain<=expected:raise ValueError("Invalid uncertain population")
    for k in KS:
        directory=out/"calibration"/f"k{k}"
        rows=jl(directory/"chunked_all.jsonl")
        if len(rows)!=len(uncertain) or {r["id"] for r in rows}!=uncertain:
            raise ValueError(f"k={k}: incomplete uncertain-input chunk calibration")
        if any(r.get("generation_contract")!=CONTRACT or not 0<=r["tokens"]<=80 or r["N"]!=len(r["chunks"]) for r in rows):
            raise ValueError(f"k={k}: chunk contract/schema mismatch")
        # Reconstruct the calibration helper's burst stream without importing a live client.
        for policy in ("dia","edf","fifo"):
            path=directory/f"run_calib_{policy}.jsonl"
            meta=next(r for r in jl(path) if r.get("e")=="meta")
            stream_cfg=dict(meta["cfg"],stream_uncertain_ids=[i for i in split["test"] if i in uncertain])
            stream=make_stream(split["test"],stream_cfg,991,"burst")
            entry=dict(tag=f"calib_{policy}",group="calibration",k=k,policy=policy,
                       cfg=meta["cfg"],corunner=None,repetition=0,stream_seed=991)
            verify_run(path,entry,stream)
            audit=directory/f"audit_calib_{policy}.json"
            if not audit.exists() or not json.loads(audit.read_text())["workers_finished"]:
                raise ValueError(f"k={k}: calibration worker audit missing/failed")

def summarize(out, plan, streams):
    manifest=json.loads((out/"session.json").read_text())
    if manifest.get("signature",{}).get("profile")!=PROFILE:
        raise ValueError("Session profile mismatch: old full-campaign sessions are not supplemental sessions")
    validate_plan(plan)
    verify_inputs(out)
    result=[]
    for entry in plan:
        path=out/"evaluation"/f"run_{entry['tag']}.jsonl"
        result.append(verify_run(path,entry,streams[entry["tag"]]))
        audit=out/"evaluation"/f"audit_{entry['tag']}.json"
        if not audit.exists() or not json.loads(audit.read_text())["workers_finished"]:
            raise ValueError(f"{entry['tag']}: worker audit missing/failed")
    with (out/"run_summary.csv").open("w",newline="",encoding="utf-8") as f:
        writer=csv.DictWriter(f,fieldnames=list(result[0]));writer.writeheader();writer.writerows(result)
    # Paired triplets, rather than job-level pseudoreplication.
    inject=[r for r in result if r["group"]=="inject_L4"]
    paired=[]
    for rep in range(INJECTION_REPS):
        group={r["policy"]:r for r in inject if r["repetition"]==rep}
        paired.append(dict(repetition=rep,stream_seed=500+rep,
            **{f"{p}_{key}":group[p][key] for p in ("hfb_safe","hfb","fast_only")
               for key in ("brake_jobs","miss_brake","useful_correct","wrong","corunner_calls")},
            hfb_minus_dia_misses=group["hfb"]["miss_brake"]-group["hfb_safe"]["miss_brake"]))
    save(out/"injection_triplets.json",paired)
    save(out/"COMPLETE.json",dict(profile=PROFILE,generation_contract=CONTRACT,
        evaluation_runs=len(result),in_situ_calibration_runs=9,ks=list(KS),
        note="Completeness passed, not a deadline, correctness, WCET or population guarantee"))
    return result

def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-id")
    ap.add_argument("--resume",action="store_true")
    ap.add_argument("--plan-only",action="store_true")
    ap.add_argument("--verify-only",action="store_true")
    a=ap.parse_args(argv)
    import analysis
    if a.plan_only:
        base=ROOT/"results/traces/live3/C-m5max-128gb-20261203"
        cal={k:json.loads((base/f"k{k}/sizing.json").read_text()) for k in KS}
        # Pure local grid helper, imported only here with an isolated bootstrap directory avoided.
        def minimum(cb,cf,q,ti,df):
            for i in range(1,800):
                db=round(i*.05,2)
                if analysis.hard_test_noserver([(cb,db,db),(cf,ti,df)],q)[0]: return db
        plan=build_plan(cal,analysis.hard_test,analysis.hard_test_noserver,minimum)
        counts={g:sum(r["group"]==g for r in plan) for g in sorted({r["group"] for r in plan})}
        print(json.dumps(dict(illustrative_historical_bounds_only=True,evaluation_groups=counts,
            evaluation_runs=len(plan),in_situ_calibration_runs=9,total_live_horizon_minutes=58),indent=2))
        return
    if not a.run_id: ap.error("--run-id is required")
    import re
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,80}",a.run_id): ap.error("Invalid run id")
    out=ROOT/"results/m5-reruns"/a.run_id
    if a.verify_only:
        plan=json.loads((out/"run_plan.json").read_text())
        streams=json.loads((out/"input_streams.json").read_text())
        summarize(out,plan,streams)
        print("VERIFY COMPLETE: uncertain-only chunk data, 9 calibration and 20 evaluation logs checked; no model calls")
        return
    if sys.platform!="darwin": raise SystemExit("Measurement requires macOS on M5 Max")
    if os.environ.get("P3_MOCK_UNC"): raise SystemExit("Unset P3_MOCK_UNC; smoke-test populations are not accepted")
    if out.exists() and not a.resume: raise SystemExit("Output exists; use --resume for the same session, or a new run id")
    if a.resume and not (out/"session.json").exists(): raise SystemExit("Cannot resume without session manifest")
    os.environ["P3_LV"]=str(out/"bootstrap")
    import live3_common as X
    import llm, stats, prototype
    L=X.L
    if llm.GENERATION_CONTRACT!=CONTRACT: raise SystemExit("Generation contract mismatch")
    if Path(L.MARK).exists(): raise SystemExit(f"Existing timing marker: {L.MARK}; coordinate before starting")
    out.mkdir(parents=True,exist_ok=True)
    environment=X.record_env(str(out),dict(experiment=PROFILE,generation_contract=CONTRACT))
    if "M5 Max" not in (environment.get("cpu") or ""): raise SystemExit("This protocol requires an M5 Max")
    source_names=["llm.py","prototype.py","live_campaign.py","live3_common.py","stats.py","analysis.py","run_m5_review.py","base_config.json"]
    signature=dict(profile=PROFILE,contract=CONTRACT,
        sources={n:hashlib.sha256((ROOT/"src"/n).read_bytes()).hexdigest() for n in source_names},
        environment={k:environment.get(k) for k in ("cpu","mem_bytes","os","python","ollama_version","models")},
        dataset_sha256=hashlib.sha256((ROOT/"data/hwu_sample.jsonl").read_bytes()).hexdigest())
    manifest=out/"session.json"
    if manifest.exists():
        if json.loads(manifest.read_text())["signature"]!=signature:
            raise SystemExit("Source/environment changed: preserve session and use a new run id")
    else:
        save(manifest,dict(signature=signature,revision=subprocess.check_output(["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip(),
            ks=list(KS),repetitions=dict(service=SERVICE_REPS,chunk=CHUNK_REPS,injection=INJECTION_REPS),horizon_s=HORIZON,order_seed=ORDER_SEED,
            injection=dict(window=[40,80],mode="same back-to-back 14B request, 120 output-token cap",
                           actual_call_counts="recorded; not assumed equal across policies")))
    X.ensure_incidents(str(out),PROFILE)
    original=L.run_policy
    L.run_policy=lambda *args,**kw:audited_policy(L,prototype,original,*args,**kw)
    try:
        L.wait_exclusive(PROFILE);L.warm()
        def fast_measure(i):
            row=llm.call(L.FAST,llm.SYS_FAST,L.ITEMS[i]["text"],6,logprobs=True,keep_alive="60m")
            if not isinstance(row.get("conf"),(int,float)) or not math.isfinite(row["conf"]) or not 0<=row["conf"]<=1:
                raise RuntimeError("Fast confidence missing/invalid; retain session and report")
            row.update(id=i,label=L.ITEMS[i]["label"]);return row
        fast=collect_items(out,"fast",sorted(L.ITEMS),fast_measure)
        write_jsonl(out/"fast_fresh.jsonl",fast)
        L.FASTTR={r["id"]:r for r in fast}
        A,B,test=L.split();theta=L.theta_from(A)
        uncertain=sorted(i for i in L.FASTTR if L.FASTTR[i]["conf"]<theta)
        if not uncertain: raise RuntimeError("No uncertain population")
        save(out/"splits.json",dict(A=A,B=B,test=test,theta=theta,uncertain=uncertain))
        calibrations={};cal_summaries=[]
        for k in KS:
            directory=out/"calibration"/f"k{k}";directory.mkdir(parents=True,exist_ok=True)
            def chunk_measure(i):
                row=L.chunked_measure(L.ITEMS[i]["text"],k)
                row.update(id=i,label=L.ITEMS[i]["label"],k=k);return row
            chunks=collect_items(out,f"chunk_k{k}",uncertain,chunk_measure)
            if any(r.get("generation_contract")!=CONTRACT or r["tokens"]>80 for r in chunks):
                raise RuntimeError("Chunk contract/token cap mismatch")
            write_jsonl(directory/"chunked_all.jsonl",chunks)
            cal=X.calibrate(str(directory),k,uncertain,A,test,theta,HORIZON,
                sizing_role="promise" if k == 8 else "measurement_only")
            cfg=cal["cfg"];cfg.update(jitter=L.B["jitter"],stream_uncertain_ids=[i for i in test if i in uncertain])
            calibrations[k]=cal
            by={r["id"]:r for r in chunks};escB=[i for i in B if i in by]
            if not escB:raise RuntimeError("No uncertain calibration-B inputs")
            x=sum(by[i]["N"]<=cfg["allow_chunks"] and by[i]["pred"]==L.ITEMS[i]["label"] for i in escB)
            cal_summaries.append(dict(k=k,theta=theta,nhat=cfg["allow_chunks"],n_B=len(escB),x_B=x,
                CP_lower=stats.cp_lower(x,len(escB),L.B["delta"]/2),CP_confidence=1-L.B["delta"]/2,
                N_median=stats.empirical_quantile([r["N"] for r in chunks],.5),N_max=max(r["N"] for r in chunks),
                escalation_median_s=stats.empirical_quantile([sum(r["chunks"]) for r in chunks],.5),
                accuracy=sum(r["pred"]==r["label"] for r in chunks)/len(chunks),
                analytic_grid_minima={str(t):X.min_brake_deadline(cal["C_brake"],cal["C_fast"],cal["qbar"],t,cfg["fast_deadline"]) for t in (.75,1.,1.5)},
                configuration=cfg))
            # Independently validate all provisional calibration logs too.
            for policy in ("dia","edf","fifo"):
                path=directory/f"run_calib_{policy}.jsonl"
                meta=next(r for r in jl(path) if r.get("e")=="meta")
                entry=dict(tag=f"calib_{policy}",group="calibration",k=k,policy=policy,
                           cfg=meta["cfg"],corunner=None,repetition=0,stream_seed=991)
                stream=L.make_stream(meta["cfg"]["T_I"],HORIZON,991,test,theta)
                verify_run(path,entry,stream)
        save(out/"calibration_summary.json",cal_summaries)
        plan=build_plan(calibrations,analysis.hard_test,analysis.hard_test_noserver,X.min_brake_deadline)
        streams={r["tag"]:make_stream(test,r["cfg"],r["stream_seed"],r["stream_kind"]) for r in plan}
        save(out/"run_plan.json",plan);save(out/"input_streams.json",streams)
        evaluation=out/"evaluation";evaluation.mkdir(exist_ok=True)
        X.write_order(str(evaluation),plan,ORDER_SEED)
        L.LV=str(evaluation)
        for pos,entry in enumerate(plan,1):
            print(f"[{pos}/20] {entry['tag']}",flush=True)
            L.run_policy(entry["policy"],entry["cfg"],streams[entry["tag"]],entry["tag"],corunner=entry["corunner"])
            verify_run(evaluation/f"run_{entry['tag']}.jsonl",entry,streams[entry["tag"]])
            save(out/"progress.json",dict(last_verified_run=entry["tag"],verified_in_plan_order=pos,total=20))
        summarize(out,plan,streams)
        print("COMPLETE: 3 chunk calibrations, 9 in-situ calibration runs, 20 evaluation runs",flush=True)
        print("RESULT DIRECTORY:",out,flush=True)
    finally:
        L.run_policy=original;X.guard_marker()

if __name__=="__main__":main()
