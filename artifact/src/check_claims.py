"""Selected saved-claim checks for the current Overleaf tree; not an exhaustive paper/proof audit."""
import csv, json, re, sys
from pathlib import Path
from stats import empirical_quantile
ROOT=Path(__file__).resolve().parents[1]; MS=ROOT.parent/"manuscript"
M=dict(re.findall(r"\\newcommand\{\\(\w+)\}\{(.*)\}",(MS/"generated/macros.tex").read_text()))
def csvs(n):return list(csv.DictReader((ROOT/"results"/n).open()))
def jl(p):return [json.loads(x) for x in p.read_text().splitlines()]
checks=[]
def check(label,ok):
    checks.append(bool(ok)); print(("OK   " if ok else "FAIL ")+label)
def macro(key,value):check(key,M.get(key)==str(value))
bdir=next((ROOT/"results/traces/live3").glob("B-*"));mid=bdir.name[2:]
b=csvs(f"live3_B-{mid}_runs.csv");c=csvs(f"live3_C-{mid}_runs.csv");cs=csvs(f"live3_C-{mid}_summary.csv")
check("load-sweep inventory",len(b)==50);check("chunk-sweep inventory",len(c)==6)
macro("LiveAllRuns",105);macro("SesThreeNomRuns",40)
check("nominal comparisons exclude four controls",sum(r["group"] in ("L1","L2","L3","L4") for r in b)==40 and sum(r["policy"]=="fast_only" for r in b)==4)
for policy,tag,expected,uc in [("hfb","Hfb",[9,15,15],278),("hfb_safe","Def",[1,1,2],251)]:
    runs=sorted((r for r in b if r["group"]=="tightinj" and r["policy"]==policy),key=lambda r:r["run"])
    counts=[];useful=0;nj=0
    for r in runs:
        raw=jl(bdir/f"run_{r['run']}.jsonl");segs=[e for e in raw if e.get("e")=="seg" and e["kind"]=="brake"]
        commits=[e for e in raw if e.get("e")=="commit"]
        miss=sum(bool(e.get("miss")) for e in segs);counts.append(miss);nj+=len(segs)
        useful+=sum(e["src"]!="fallback" and e["pred"]==e["label"] for e in commits)
        rb=[e["end"]-e["rel"] for e in segs]
        check(r["run"]+" raw misses",miss==int(r["miss_brake"]))
        check(r["run"]+" p99",abs(float(r["p99_resp_brake"])-empirical_quantile(rb,.99))<1e-9)
    check(policy+" paired misses",counts==expected);check(policy+" brake denominator",nj==555)
    check(policy+" useful commits",useful==uc)
    macro(f"SesThreeInj{tag}Miss",sum(counts));macro(f"SesThreeInj{tag}MissList",", ".join(map(str,counts)))
    macro(f"SesThreeInj{tag}Useful",f"{useful/3:.1f}")
check("all actual chunk runs at 1.5 seconds",{float(r["brake_deadline"]) for r in c}=={1.5})
for k,word,minimum in [(4,"Four",.5),(8,"Eight",.65),(16,"Sixteen",.8)]:
    row=next(r for r in cs if int(r["k"])==k)
    macro(f"KSw{word}DBmin",f"{float(row['DBmin_TI0.75']):.2f}")
    check(f"k={k} analytic grid minimum",float(row["DBmin_TI0.75"])==minimum)
main={(r["scenario"],r["policy"]):r for r in csvs("sim_main.csv")}
for pol,tag in [("hfb_safe","Def"),("fast_only","Fast")]:
    for metric,prefix in [("useful","Useful"),("wrong","Wrong")]:macro(prefix+"Iid"+tag,f"{100*float(main['iid',pol][metric]):.1f}")
for file,rows,miss,scns in [("tab_sim_live.tex",csvs("sim_main.csv"),"hard_miss",["iid","burst","overload","tenant","stress","inject"]),("tab_sim_tight.tex",csvs("tight_config.csv"),"misses",["iid","burst","overload","stress"])]:
    text=(MS/"generated"/file).read_text();key={(r["scenario"],r["policy"]):r for r in rows}
    for p in ["fifo1","edf_inline","mean_budget","fast_only","hfb","dia","hfb_safe"]:
        check(file+" "+p,all(f"{100*float(key[s,p]['useful']):.1f} ({key[s,p][miss]})" in text for s in scns))
sections="\n".join(p.read_text() for p in (MS/"sections").glob("*.tex"))
check("no dangling citation ties",not re.search(r"~[,.;]",sections))
check("proxy identified", "fixed prompt" in sections and "one token" in sections)
check("historical correspondence limit visible","Matched calibration and service runs are still required" in sections)
check("missing injected control explicit","There is no Fast-only control with the same co-runner at L4" in sections)
check("chunk live deadline explicit","all used $D_B=1.5$" in sections)
check("conditional headline", "conditional schedulability under assumed execution bounds" in (MS/"sections/00-abstract.tex").read_text())
check("population promise", "nominal admitted population" in (MS/"sections/05-analysis.tex").read_text())
for p in MS.rglob("*.tex"):
    for inp in re.findall(r"\\input\{([^}]+)\}","\n".join(x for x in p.read_text().splitlines() if not x.lstrip().startswith("%"))):
        if inp.startswith("../"):continue
        target=MS/(inp if inp.endswith(".tex") else inp+".tex")
        check("input "+str(target.relative_to(MS)),target.exists() or (p.parent/target.name).exists())
print(f"\n{sum(checks)}/{len(checks)} selected checks passed")
sys.exit(0 if all(checks) else 1)
