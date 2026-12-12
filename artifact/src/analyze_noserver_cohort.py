"""Independent raw-log audit and supplemental tables for the completed v4 cohort. No inference."""
import csv, hashlib, json
from pathlib import Path
import run_m5_noserver as N
import run_m5_review as M

SESSION='m5-noserver-20261210-review'
ROOT=Path(__file__).resolve().parents[1]
GEN=ROOT.parent/'manuscript/generated'

def main():
    directory=ROOT/'results/m5-reruns'/SESSION
    # The repository verifier refreshes derived summaries. Preserve the supplied delivery bytes.
    saved={name:(directory/name).read_bytes() for name in ('COMPLETE.json','run_summary.csv')}
    try:
        N.verify(directory)
    finally:
        for name,data in saved.items():(directory/name).write_bytes(data)
    manifest=json.loads((directory/'session.json').read_text())
    for name,expected in manifest['signature']['sources'].items():
        # Prefer the acquisition snapshot for files revised after data collection.
        snapshot=ROOT/'provenance'/SESSION/name
        source=snapshot if snapshot.is_file() else ROOT/'src'/name
        data=source.read_bytes()
        assert expected in {hashlib.sha256(data).hexdigest(),hashlib.sha256(data.replace(b'\r\n',b'\n')).hexdigest()},name
    data=(ROOT/'data/hwu_sample.jsonl').read_bytes()
    assert manifest['signature']['dataset'] in {hashlib.sha256(data).hexdigest(),hashlib.sha256(data.replace(b'\r\n',b'\n')).hexdigest()}
    plan=json.loads((directory/'run_plan.json').read_text());records=[]
    for entry in plan:
        raw=M.jl(directory/'evaluation'/f"run_{entry['tag']}.jsonl")
        cfg=entry['cfg'];segments=[r for r in raw if r.get('e')=='seg'];commits=[r for r in raw if r.get('e')=='commit']
        fast={r['id']:r for r in segments if r['kind']=='fast'}
        for r in segments:
            if r['kind'] in ('brake','fast'):
                assert bool(r['miss'])==(r['end']>r['dl']+1e-6)
            bound=cfg['C_brake'] if r['kind']=='brake' else cfg['C_fast'] if r['kind']=='fast' else cfg['qbar']
            assert bool(r.get('over'))==(r['dur']>bound)
        assert all(r['label']==fast[r['job']]['label'] for r in commits)
        cr=next((r for r in raw if r.get('e')=='corunner'),None)
        audit=json.loads((directory/'evaluation'/f"audit_{entry['tag']}.json").read_text())
        if cr:assert audit['final_corunner_calls']==[cr['calls']]
        row=dict(run=entry['tag'],group=entry['group'],k=entry['k'],policy=entry['policy'],rep=entry['repetition'],
            decisions=len(commits),brake_jobs=sum(r['kind']=='brake' for r in segments),
            brake_misses=sum(r['end']>r['dl']+1e-6 for r in segments if r['kind']=='brake'),
            fast_misses=sum(r['end']>r['dl']+1e-6 for r in segments if r['kind']=='fast'),
            correct=sum(r['src']!='fallback' and r['pred']==r['label'] for r in commits),
            wrong=sum(r['src']!='fallback' and r['pred']!=r['label'] for r in commits),
            fallback=sum(r['src']=='fallback' for r in commits),
            overruns=sum(bool(r.get('over')) for r in segments),safe_entries=sum(r.get('e')=='safe_enter' for r in raw),
            corunner_calls=cr['calls'] if cr else 0,
            late_commits=sum(r['t']>fast[r['job']]['rel']+cfg['decision_deadline']+1e-6 for r in commits))
        records.append(row)
    assert len(records)==15 and sum(r['late_commits'] for r in records)==0
    supplied={r['run']:r for r in csv.DictReader((directory/'run_summary.csv').open())}
    mapping=dict(correct='useful_correct',brake_misses='miss_brake',fast_misses='miss_fast',overruns='overrun_segments',rep='repetition')
    for row in records:
        for key,value in row.items():
            if key in ('run','group','policy'):continue
            if key=='late_commits':continue
            assert int(supplied[row['run']][mapping.get(key,key) if key!='decisions' else 'jobs'])==value,(row['run'],key)
    policies=['hfb_safe','hfb','fast_only'];names={'hfb_safe':r'\DIA{}','hfb':'Hard-first BG','fast_only':'Fast-only'}
    inj={(r['rep'],r['policy']):r for r in records if r['group']=='inject_L4'}
    chunk={k:[r for r in records if r['group']=='chunk_common' and r['k']==k] for k in (4,8,16)}
    differences=[inj[i,'hfb']['brake_misses']-inj[i,'hfb_safe']['brake_misses'] for i in range(3)]
    assert differences==[0,4,-1]
    totals={p:{key:sum(inj[i,p][key] for i in range(3)) for key in ('decisions','brake_jobs','brake_misses','correct','wrong','fallback','overruns','safe_entries','corunner_calls')} for p in policies}
    assert [(totals[p]['brake_misses'],totals[p]['correct'],totals[p]['wrong'],totals[p]['fallback']) for p in policies]==[(2,243,34,139),(5,267,38,111),(0,147,9,260)]
    def table(head,spec,rows):
        return r'\begin{tabular}{@{}'+spec+r'@{}}\toprule'+'\n'+head+r'\\\midrule'+'\n'+'\n'.join(' & '.join(map(str,row))+r'\\' for row in rows)+'\n'+r'\bottomrule\end{tabular}'+'\n'
    GEN.mkdir(exist_ok=True)
    controls = []
    for policy in policies:
        misses = ', '.join(str(inj[i, policy]['brake_misses']) for i in range(3))
        controls.append([names[policy], misses, *(totals[policy][key] for key in ('correct','wrong','fallback'))])
    (GEN/'tab_revised_controls.tex').write_text(table(
        'Policy & Misses & Correct & Wrong & Fallback', 'llrrr', controls))
    advantage = {key: totals['hfb_safe'][key] - totals['fast_only'][key]
                 for key in ('correct', 'wrong', 'fallback')}
    sensitivity = dict(dia_minus_fast=advantage,
                       decision_utility_crossover=advantage['correct']/advantage['wrong'],
                       leave_one_triplet_out=[sum(differences)-d for d in differences])
    macros = {
        'RevisedExtraCorrect': advantage['correct'],
        'RevisedExtraWrong': advantage['wrong'],
        'RevisedFewerFallback': -advantage['fallback'],
        'RevisedDecisions': totals['fast_only']['decisions'],
        'RevisedCrossover': f"{sensitivity['decision_utility_crossover']:.2f}",
    }
    (GEN/'revised_service.tex').write_text(''.join(
        rf'\newcommand{{\{name}}}{{{value}}}' + '\n' for name, value in macros.items()))
    (GEN/'tab_v4_chunks.tex').write_text(table(r'$k$ & Correct & Wrong & Fallback & Brake misses & Overruns & Safe entries','rrrrrrr',
        [[k]+[sum(r[key] for r in chunk[k]) for key in ('correct','wrong','fallback','brake_misses','overruns','safe_entries')] for k in (4,8,16)]))
    (GEN/'tab_v4_triplets.tex').write_text(table('Rep. & Policy & Decisions & Brake misses & Correct & Wrong & Fallback & Co-runner calls','llrrrrrr',
        [[i,names[p]]+[inj[i,p][key] for key in ('decisions','brake_misses','correct','wrong','fallback','corunner_calls')] for i in range(3) for p in policies]))
    (GEN/'tab_v4_totals.tex').write_text(table('Policy & Correct & Wrong & Fallback & Brake misses & Overruns & Safe entries','lrrrrrr',
        [[names[p]]+[totals[p][key] for key in ('correct','wrong','fallback','brake_misses','overruns','safe_entries')] for p in policies]))
    bounds=[]
    for k in (4,8,16):
        size=json.loads((directory/f'calibration/k{k}/sizing.json').read_text())
        bounds.append([k]+[f"{size[key]:.3f}" for key in ('C_brake','C_fast','qbar')]+[size['nhat']])
    (GEN/'tab_v4_bounds.tex').write_text(table(r'$k$ & $C_B$ (s) & $C_F$ (s) & $\bar q$ (s) & $\hat n$','rrrrr',bounds))
    report=dict(session=SESSION,pinned_revision='eef22938a9450dc64399c16c8e64646f480a5251',
        archive_sha256='976766c6c69fa17b3b60f2858dff177ef3631273d1532f069acff423120ff0d3',
        complete=json.loads((directory/'COMPLETE.json').read_text()),records=records,totals=totals,
        paired_BG_minus_DIA=differences,descriptive_sensitivity=sensitivity,late_commits=0,decisions=sum(r['decisions'] for r in records),
        interpretation='Separate revised-executor cohort; mixed paired effects; no promise-service validation')
    (ROOT/'validation/noserver-v4-audit.json').write_text(json.dumps(report,indent=2)+'\n')
    print('PASS: 15 raw evaluations, flags/commits/source hashes and summaries; paired differences',differences)
    print('Generated the main control table and four supplemental tables; historical CSVs and headline counts unchanged')

if __name__=='__main__':main()
