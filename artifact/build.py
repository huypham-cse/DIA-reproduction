"""Portable saved-trace build. No model calls. Run: python build.py [all|paper|render|claims]."""
import argparse, os, subprocess, sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
MS=ROOT.parent/"manuscript"
os.environ["PYTHONHASHSEED"]="0"
os.environ["PYTHONUTF8"]="1"
def run(args,cwd=ROOT):
    print("+", " ".join(map(str,args)),flush=True)
    subprocess.run(list(map(str,args)),cwd=cwd,check=True)
def script(name):run([sys.executable,ROOT/"src"/name])
def analyse():
    for name in ["experiments.py","independence.py","monitor_sensitivity.py","overheads.py","monitor_h_sweep.py","live3_analysis.py","render.py","review_evidence.py","analyze_noserver_cohort.py","format_supplement_tables.py"]:script(name)
    for name in ["fig_demand.py","fig_tradeoff.py","fig_timing.py","fig_overrun.py","fig_promise.py"]:run([sys.executable,MS/"figs"/name],MS)
    script("check_claims.py")
def paper():
    # Known generated auxiliaries only; make the submitted source build from scratch.
    for name in ["main", "supplementary"]:
        for ext in ["aux","bbl","blg","out","log","spl","abs","fls","fdb_latexmk"]:
            (MS/f"{name}.{ext}").unlink(missing_ok=True)
    for name in ["fig_problem","fig_teaser"]:run(["pdflatex","-interaction=nonstopmode","-halt-on-error","-output-directory=figs",f"figs/{name}.tex"],MS)
    run(["pdflatex","-interaction=nonstopmode","-halt-on-error","fig_arch.tex"],MS/"figs")
    # Main auxiliary labels must exist before the supplement imports them.
    for name in ["main","supplementary"]:
        run(["pdflatex","-interaction=nonstopmode","-halt-on-error",name+".tex"],MS)
        run(["bibtex",name],MS)
        for _ in range(2):run(["pdflatex","-interaction=nonstopmode","-halt-on-error",name+".tex"],MS)
if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("target",nargs="?",default="all",choices=["all","paper","claims","render"]);args=parser.parse_args()
    if args.target=="all":analyse()
    elif args.target=="paper":paper()
    elif args.target=="claims":script("check_claims.py")
    elif args.target=="render":
        for name in ["live3_analysis.py","render.py","review_evidence.py","analyze_noserver_cohort.py","format_supplement_tables.py"]:script(name)
