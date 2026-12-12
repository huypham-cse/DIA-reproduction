"""Download (if absent) and sample the HWU64 home-robot command corpus (Liu et al., IWSDS 2019; CC BY 4.0).
Task: classify a spoken command to a home robot into one of 18 scenarios. Balanced seeded sample."""
import csv, json, os, random, urllib.request, hashlib
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
URL = "https://raw.githubusercontent.com/xliuhw/NLU-Evaluation-Data/master/AnnotatedData/NLU-Data-Home-Domain-Annotated-All.csv"
RAW = os.path.join(ROOT, "data/raw/NLU-Data-Home-Domain-Annotated-All.csv")
OUT = os.path.join(ROOT, "data/hwu_sample.jsonl")
PER_CLASS, SEED = 56, 2027
def main():
    if not os.path.exists(RAW):
        urllib.request.urlretrieve(URL, RAW)
    rows = list(csv.DictReader(open(RAW, encoding="utf-8"), delimiter=";"))
    rows = [r for r in rows if r["status"] not in ("IRR", "IRR_XL") and r["answer"].strip()]
    seen, by = set(), {}
    for r in rows:
        t = r["answer"].strip()
        if t.lower() in seen: continue
        seen.add(t.lower()); by.setdefault(r["scenario"], []).append(r)
    rng = random.Random(SEED); out = []
    for sc in sorted(by):
        pool = sorted(by[sc], key=lambda r: (r["userid"], r["answerid"]))
        for r in rng.sample(pool, PER_CLASS):
            out.append({"text": r["answer"].strip(), "label": sc, "intent": r["intent"], "src_id": r["answerid"]})
    rng.shuffle(out)
    for i, o in enumerate(out): o["id"] = i
    with open(OUT, "w") as f:
        for o in out: f.write(json.dumps(o) + "\n")
    print(len(out), "items;", hashlib.sha256(open(RAW, "rb").read()).hexdigest()[:16])
if __name__ == "__main__": main()
