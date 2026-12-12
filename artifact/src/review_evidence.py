"""Independent raw-log injection recount and per-run telemetry, no inference."""
import csv, json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def rows(p):return [json.loads(x) for x in p.read_text().splitlines()]
def main():
    folder=next((ROOT/"results/traces/live3").glob("B-*"))
    out=[]
    for p in sorted(folder.glob("run_tightinj_*.jsonl")):
        events=rows(p);meta=next(e for e in events if e.get("e")=="meta")
        seg=[e for e in events if e.get("e")=="seg" and e["kind"]=="brake"]
        commits=[e for e in events if e.get("e")=="commit"]
        telemetry=next((e["rows"] for e in events if e.get("e")=="telemetry"),[])
        cr=next(e for e in events if e.get("e")=="corunner")
        def vals(k):return [e[k] for e in telemetry if isinstance(e.get(k),(float,int))]
        loads,gpus=vals("load1"),vals("gpu")
        out.append(dict(run=p.stem[4:],policy=meta["policy"],brake_jobs=len(seg),misses=sum(bool(e.get("miss")) for e in seg),
            useful=sum(e["src"]!="fallback" and e["pred"]==e["label"] for e in commits),
            corunner_calls=cr["calls"],window_start=cr["window"][0],window_end=cr["window"][1],telemetry_samples=len(telemetry),
            load1_mean=sum(loads)/len(loads) if loads else "",load1_max=max(loads) if loads else "",
            gpu_mean=sum(gpus)/len(gpus) if gpus else "",gpu_max=max(gpus) if gpus else ""))
    target=ROOT/"results/review_injection.csv"
    with target.open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(out[0]));w.writeheader();w.writerows(out)
    print("wrote",target,len(out),"runs")
if __name__=="__main__":main()
