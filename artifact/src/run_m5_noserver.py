"""Independent default-DIA supplement. No promise sizing; --plan-only is offline."""
import argparse, hashlib, json, os, shutil, subprocess, sys
from pathlib import Path
import random
import run_m5_review as M

PROFILE="supplemental-m5-v4-independent-noserver"
FAST_DEADLINE=3.0
DECISION_DEADLINE=6.0

def build_plan(cal, minimum, test):
    # Freeze these deadlines before future evaluations; never infer them from a failed promise search.
    minima=[minimum(cal[k]['C_brake'],cal[k]['C_fast'],cal[k]['qbar'],1.5,FAST_DEADLINE) for k in M.KS]
    if any(x is None for x in minima):raise ValueError('No common no-server configuration')
    db=max(1.5,*minima);plan=[]
    def add(group,k,rep,pol,cfg,seed,kind,injection=None):
        tasks=[(cfg['C_brake'],cfg['brake_period'],cfg['brake_deadline']),
               (cfg['C_fast'],cfg['T_I'],cfg['fast_deadline'])]
        if not test(tasks,cfg['qbar'])[0]:raise ValueError('No-server sufficient test failed')
        plan.append(dict(tag=f'{group}_k{k}_{pol}_{rep}',group=group,k=k,repetition=rep,
                         policy=pol,cfg=cfg,stream_seed=seed,stream_kind=kind,corunner=injection))
    for k in M.KS:
        cfg=dict(cal[k]['cfg'],fast_deadline=FAST_DEADLINE,decision_deadline=DECISION_DEADLINE,
                 T_I=1.5,brake_period=db,brake_deadline=db)
        for rep in range(2):add('chunk_common',k,rep,'hfb_safe',dict(cfg),200+rep,'iid')
    c=cal[8]
    dmin=minimum(c['C_brake'],c['C_fast'],c['qbar'],.75,FAST_DEADLINE)
    if dmin is None:raise ValueError('No L4 no-server configuration')
    cfg=dict(c['cfg'],fast_deadline=FAST_DEADLINE,decision_deadline=DECISION_DEADLINE,
             T_I=.75,brake_period=dmin,brake_deadline=dmin,level='L4',analytic_DB_min=dmin)
    for rep in range(3):
        for pol in ('hfb_safe','hfb','fast_only'):
            add('inject_L4',8,rep,pol,dict(cfg),500+rep,'burst',[40.,80.])
    random.Random(M.ORDER_SEED).shuffle(plan)
    validate_plan(plan)
    return plan

def validate_plan(plan):
    if len(plan)!=15 or len({r['tag'] for r in plan})!=15:
        raise ValueError('Expected 15 distinct no-server evaluations')
    if {r['group'] for r in plan}!={'chunk_common','inject_L4'}:
        raise ValueError('Unexpected evaluation group')
    chunks=[r for r in plan if r['group']=='chunk_common']
    if len(chunks)!=6 or {(r['k'],r['policy'],r['repetition']) for r in chunks}!={(k,'hfb_safe',i) for k in M.KS for i in range(2)}:
        raise ValueError('Incomplete chunk comparison')
    for field in ('T_I','brake_period','brake_deadline','fast_deadline','decision_deadline'):
        if len({r['cfg'][field] for r in chunks})!=1:raise ValueError('Unmatched common deadlines')
    if any(r['cfg']['fast_deadline']!=FAST_DEADLINE or r['cfg']['decision_deadline']!=DECISION_DEADLINE for r in plan):
        raise ValueError('Frozen deadlines changed')
    for rep in range(3):
        group=[r for r in plan if r['group']=='inject_L4' and r['repetition']==rep]
        if len(group)!=3 or {r['policy'] for r in group}!={'hfb_safe','hfb','fast_only'}:
            raise ValueError('Incomplete injection triplet')
        if any(r['k']!=8 or r['cfg']!=group[0]['cfg'] or r['cfg']['T_I']!=.75 or r['stream_seed']!=500+rep or r['stream_kind']!='burst' or r['corunner']!=[40.,80.] for r in group):
            raise ValueError('Unmatched injection configuration/stream/window')

def adopt_partial(parent,out,environment):
    """Explicit lineage, never mutate the supplied session or cherry-pick bounds across sessions."""
    manifest=json.loads((parent/'session.json').read_text())
    sig=manifest['signature']
    if sig['profile']!='supplemental-m5-review-v3-role-sizing':raise ValueError('Unsupported parent profile')
    if any(environment.get(k)!=v for k,v in sig['environment'].items()):
        raise ValueError('Parent environment differs; collect a separate fresh cohort')
    for name in ('llm.py','prototype.py','stats.py','analysis.py','base_config.json'):
        data=(M.ROOT/'src'/name).read_bytes()
        hashes={hashlib.sha256(data).hexdigest(),hashlib.sha256(data.replace(b'\r\n',b'\n')).hexdigest()}
        if sig['sources'][name] not in hashes:raise ValueError(f'Execution-critical parent source differs: {name}')
    fast=M.jl(parent/'fast_fresh.jsonl');split=json.loads((parent/'splits.json').read_text())
    if len(fast)!=1008 or len({r['id'] for r in fast})!=1008:raise ValueError('Incomplete parent fast data')
    data=(M.ROOT/'data/hwu_sample.jsonl').read_bytes()
    if sig['dataset_sha256'] not in {hashlib.sha256(data).hexdigest(),hashlib.sha256(data.replace(b'\r\n',b'\n')).hexdigest()}:
        raise ValueError('Parent dataset differs')
    expected_ids={r['id'] for r in M.jl(M.ROOT/'data/hwu_sample.jsonl')}
    if {r['id'] for r in fast}!=expected_ids:raise ValueError('Parent fast input ids differ')
    if any(not isinstance(r.get('conf'),(int,float)) or not 0<=r['conf']<=1 for r in fast):raise ValueError('Invalid parent confidence')
    expected=set(split['uncertain'])
    if expected!={r['id'] for r in fast if r['conf']<split['theta']}:raise ValueError('Parent uncertain population differs from confidence threshold')
    for k in (4,8):
        directory=parent/'calibration'/f'k{k}';rows=M.jl(directory/'chunked_all.jsonl')
        if len(rows)!=len(expected) or {r['id'] for r in rows}!=expected:raise ValueError('Parent coverage mismatch')
        if any(r['generation_contract']!=M.CONTRACT for r in rows):raise ValueError('Parent generation mismatch')
        for pol in ('dia','edf','fifo'):
            audit=json.loads((directory/f'audit_calib_{pol}.json').read_text())
            if not audit['workers_finished']:raise ValueError('Parent worker audit failed')
            meta=next(r for r in M.jl(directory/f'run_calib_{pol}.jsonl') if r.get('e')=='meta')
            streamcfg=dict(meta['cfg'],stream_uncertain_ids=[i for i in split['test'] if i in expected])
            stream=M.make_stream(split['test'],streamcfg,991,'burst')
            entry=dict(tag=f'calib_{pol}',group='calibration',k=k,policy=pol,cfg=meta['cfg'],corunner=None,repetition=0,stream_seed=991)
            M.verify_run(directory/f'run_calib_{pol}.jsonl',entry,stream)
    for name in ('fast_fresh.jsonl','splits.json') :shutil.copy2(parent/name,out/name)
    (out/'calibration').mkdir(exist_ok=True)
    for k in (4,8):shutil.copytree(parent/'calibration'/f'k{k}',out/'calibration'/f'k{k}')
    if (parent/'item_checkpoints').exists():shutil.copytree(parent/'item_checkpoints',out/'item_checkpoints')
    M.save(out/'parent_provenance.json',dict(parent_session=parent.name,original_manifest=manifest,
        inherited_calibration_runs=6,statement='Explicit protocol transition before new evaluations; no old raw record or source signature is relabelled'))

def verify(out):
    if json.loads((out/'session.json').read_text())['signature']['profile']!=PROFILE:raise ValueError('Wrong profile')
    if (out/'IMPORT_PENDING.json').exists():raise ValueError('Partial import did not complete')
    M.verify_inputs(out)
    plan=json.loads((out/'run_plan.json').read_text());streams=json.loads((out/'input_streams.json').read_text())
    validate_plan(plan)
    split=json.loads((out/'splits.json').read_text())
    expected_streams={r['tag']:M.make_stream(split['test'],r['cfg'],r['stream_seed'],r['stream_kind']) for r in plan}
    if json.loads(json.dumps(expected_streams))!=streams:raise ValueError('Saved streams differ from deterministic plan')
    result=[]
    for entry in plan:
        result.append(M.verify_run(out/'evaluation'/f"run_{entry['tag']}.jsonl",entry,streams[entry['tag']]))
        if not json.loads((out/'evaluation'/f"audit_{entry['tag']}.json").read_text())['workers_finished']:raise ValueError('Worker failed')
    import csv
    with (out/'run_summary.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(result[0]));w.writeheader();w.writerows(result)
    inherited=6 if (out/'parent_provenance.json').exists() else 0
    M.save(out/'COMPLETE.json',dict(profile=PROFILE,evaluation_runs=15,calibration_runs=9,
        inherited_calibrations=inherited,new_calibrations=9-inherited,promise_service_runs=0))

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--run-id');ap.add_argument('--from-partial',type=Path)
    ap.add_argument('--resume',action='store_true');ap.add_argument('--verify-only',action='store_true')
    ap.add_argument('--plan-only',action='store_true');a=ap.parse_args()
    import analysis
    def minimum(cb,cf,q,ti,df):
        for i in range(1,800):
            db=round(i*.05,2)
            if analysis.hard_test_noserver([(cb,db,db),(cf,ti,df)],q)[0]:return db
    if a.plan_only:
        cal={k:json.loads((M.ROOT/f'results/traces/live3/C-m5max-128gb-20261203/k{k}/sizing.json').read_text()) for k in M.KS}
        plan=build_plan(cal,minimum,analysis.hard_test_noserver)
        print(json.dumps(dict(profile=PROFILE,evaluations=len(plan),calibrations=9,promise_service=0,
            frozen_fast_deadline=FAST_DEADLINE,frozen_decision_deadline=DECISION_DEADLINE,historical_bounds_preview_only=True),indent=2));return
    import re
    if not a.run_id or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,80}',a.run_id):ap.error('Valid --run-id required')
    out=M.ROOT/'results/m5-reruns'/a.run_id
    if a.verify_only:verify(out);print('VERIFY COMPLETE: no-server only');return
    if sys.platform!='darwin':raise SystemExit('M5 Max/macOS required')
    if a.resume and a.from_partial:ap.error('Use --from-partial only when creating a new derived session')
    if out.exists() and not a.resume:raise SystemExit('Output exists; choose a new id or --resume')
    if a.resume and not (out/'session.json').exists():raise SystemExit('Cannot resume without manifest')
    if os.environ.get('P3_MOCK_UNC'):raise SystemExit('Unset P3_MOCK_UNC')
    os.environ['P3_LV']=str(out/'bootstrap')
    import live3_common as X, llm, prototype, stats
    L=X.L
    if llm.GENERATION_CONTRACT!=M.CONTRACT:raise SystemExit('Generation contract mismatch')
    if Path(L.MARK).exists():raise SystemExit('Coordinate existing timing marker before starting')
    out.mkdir(exist_ok=True,parents=True)
    env=X.record_env(str(out),dict(experiment=PROFILE))
    if 'M5 Max' not in env.get('cpu',''):raise SystemExit('M5 Max required')
    sig=dict(profile=PROFILE,deadlines=[FAST_DEADLINE,DECISION_DEADLINE],
        environment={k:env.get(k) for k in ('cpu','mem_bytes','os','python','ollama_version','models')},
        sources={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (M.ROOT/'src').glob('*.py')},
        dataset=hashlib.sha256((M.ROOT/'data/hwu_sample.jsonl').read_bytes()).hexdigest())
    if a.resume:
        if (out/'IMPORT_PENDING.json').exists():raise SystemExit('Interrupted parent import; preserve directory and start a new id')
        if json.loads((out/'session.json').read_text())['signature']!=sig:raise SystemExit('Source/environment changed')
    else:
        M.save(out/'session.json',dict(signature=sig,revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=M.ROOT,text=True).strip()))
        if a.from_partial:
            M.save(out/'IMPORT_PENDING.json',dict(parent=str(a.from_partial.resolve())))
            adopt_partial(a.from_partial.resolve(),out,env)
            (out/'IMPORT_PENDING.json').unlink()
    X.ensure_incidents(str(out),PROFILE)
    original=L.run_policy;L.run_policy=lambda *args,**kw:M.audited_policy(L,prototype,original,*args,**kw)
    try:
        L.wait_exclusive(PROFILE);L.warm()
        if not (out/'fast_fresh.jsonl').exists():
            def measure(i):
                r=llm.call(L.FAST,llm.SYS_FAST,L.ITEMS[i]['text'],6,logprobs=True,keep_alive='60m')
                if not isinstance(r.get('conf'),(float,int)) or not 0<=r['conf']<=1:raise ValueError('Invalid fast confidence')
                return dict(r,id=i,label=L.ITEMS[i]['label'])
            M.write_jsonl(out/'fast_fresh.jsonl',M.collect_items(out,'fast',sorted(L.ITEMS),measure))
        L.FASTTR={r['id']:r for r in M.jl(out/'fast_fresh.jsonl')}
        A,B,test=L.split();theta=L.theta_from(A);unc=sorted(i for i in L.FASTTR if L.FASTTR[i]['conf']<theta)
        if not unc:raise ValueError('No uncertain population')
        M.save(out/'splits.json',dict(A=A,B=B,test=test,theta=theta,uncertain=unc))
        cal={};summaries=[]
        for k in M.KS:
            directory=out/'calibration'/f'k{k}';directory.mkdir(exist_ok=True,parents=True)
            if not (directory/'chunked_all.jsonl').exists():
                def measure(i):return dict(L.chunked_measure(L.ITEMS[i]['text'],k),id=i,label=L.ITEMS[i]['label'],k=k)
                M.write_jsonl(directory/'chunked_all.jsonl',M.collect_items(out,f'chunk_k{k}',unc,measure))
            cal[k]=X.calibrate(str(directory),k,unc,A,test,theta,120.,sizing_role='measurement_only')
            cal[k]['cfg'].update(jitter=L.B['jitter'],stream_uncertain_ids=[i for i in test if i in unc])
            by={r['id']:r for r in M.jl(directory/'chunked_all.jsonl')};bb=[i for i in B if i in by];nhat=cal[k]['nhat']
            x=sum(by[i]['N']<=nhat and by[i]['pred']==L.ITEMS[i]['label'] for i in bb)
            if not bb:raise ValueError('No uncertain B inputs')
            summaries.append(dict(k=k,nhat=nhat,n_B=len(bb),x_B=x,CP_lower=stats.cp_lower(x,len(bb),L.B['delta']/2),role='measurement_only'))
        M.save(out/'calibration_summary.json',summaries)
        plan=build_plan(cal,minimum,analysis.hard_test_noserver)
        streams={r['tag']:M.make_stream(test,r['cfg'],r['stream_seed'],r['stream_kind']) for r in plan}
        M.save(out/'run_plan.json',plan);M.save(out/'input_streams.json',streams)
        directory=out/'evaluation';directory.mkdir(exist_ok=True);X.write_order(str(directory),plan,M.ORDER_SEED);L.LV=str(directory)
        for n,r in enumerate(plan,1):
            print(f"[{n}/15] {r['tag']}",flush=True)
            L.run_policy(r['policy'],r['cfg'],streams[r['tag']],r['tag'],corunner=r['corunner'])
            M.verify_run(directory/f"run_{r['tag']}.jsonl",r,streams[r['tag']])
        verify(out);print('COMPLETE: default-DIA no-server supplement; no promise service claimed')
    finally:L.run_policy=original;X.guard_marker()

if __name__=='__main__':main()
