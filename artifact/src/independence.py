"""`make all` step (PLAN.md A8): empirical check of assumption (E2) of Theorem 2 on the frozen traces.

(E2) requires the admission decision, a function of the system state at the trigger time, to be independent of
(N_j, Z_j) (chunk count, large-model correctness). In the real system the trigger time includes the fast model's
latency for that input, so a dependence could enter through it. We report, with seeded permutation p-values:
  1. isolated traces: Spearman rho between fast-model latency and N, and between fast-model latency and Z;
  2. live dispatcher (all runs): Spearman rho between the live fast-segment duration and N, Z of escalated jobs;
  3. live DIA+G runs (Session 1 campaign + injection): N and Z of admitted vs. background escalations.
These are associations on one workload and one machine; they do not prove independence.
"""
import csv, glob, json, os, random, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import live_campaign as L

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "results")
PERMS, SEED = 5000, 2027


def ranks(x):
    o = sorted(range(len(x)), key=lambda i: x[i]); r = [0.0] * len(x); i = 0
    while i < len(o):
        j = i
        while j + 1 < len(o) and x[o[j + 1]] == x[o[i]]:
            j += 1
        for t in range(i, j + 1):
            r[o[t]] = (i + j) / 2 + 1
        i = j + 1
    return r


def pearson(a, b):
    n = len(a); ma, mb = sum(a) / n, sum(b) / n
    sab = sum((x - ma) * (y - mb) for x, y in zip(a, b)); sa = sum((x - ma) ** 2 for x in a) ** .5; sb = sum((y - mb) ** 2 for y in b) ** .5
    return sab / (sa * sb) if sa and sb else 0.0


def spearman(x, y):
    return pearson(ranks(x), ranks(y))


def perm_p(stat, x, y, seed=SEED):
    """Two-sided permutation p-value of stat(x, y) under exchangeability of y."""
    obs = abs(stat(x, y)); r = random.Random(seed); y = list(y); hit = 0
    for _ in range(PERMS):
        r.shuffle(y); hit += abs(stat(x, y)) >= obs - 1e-12
    return (hit + 1) / (PERMS + 1)


def diff_means(x, g):
    a = [v for v, k in zip(x, g) if k]; b = [v for v, k in zip(x, g) if not k]
    return (sum(a) / len(a) - sum(b) / len(b)) if a and b else 0.0


def main():
    calA, calB, test = L.split(); theta = L.theta_from(calA)
    ch = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(L.LV, "chunked_all.jsonl"))}
    unc = [i for i in sorted(L.FASTTR) if L.FASTTR[i]["conf"] < theta and i in ch]
    N = {i: ch[i]["N"] for i in unc}; Z = {i: int(ch[i]["pred"] == ch[i]["label"]) for i in unc}
    rows = []
    lat = [L.FASTTR[i]["wall_s"] for i in unc]
    for name, y in (("N", [N[i] for i in unc]), ("Z", [Z[i] for i in unc])):
        rows.append({"test": f"isolated fast latency vs {name}", "population": "uncertain items", "n": len(unc),
                     "statistic": "spearman_rho", "value": spearman(lat, y), "p_perm": perm_p(spearman, lat, y)})
    # live: fast-segment duration of escalated jobs, all live runs
    runs = sorted(glob.glob(os.path.join(L.LV, "run_*.jsonl")))
    d, ids = [], []
    adm_items, adm_flag = [], []
    for p in runs:
        lg = [json.loads(l) for l in open(p)]
        fast = {e["id"]: e for e in lg if e.get("e") == "seg" and e["kind"] == "fast"}
        meta = next(e for e in lg if e.get("e") == "meta")
        for e in fast.values():
            if e["item"] in N and (e.get("conf") or 0) < meta["cfg"]["theta"]:
                d.append(e["dur"]); ids.append(e["item"])
        if meta["policy"] == "dia" and ("camp_dia" in p or "inj_dia" in p):
            for e in lg:
                if e.get("e") in ("admit", "background") and e["job"] in fast and fast[e["job"]]["item"] in N:
                    adm_items.append(fast[e["job"]]["item"]); adm_flag.append(e["e"] == "admit")
    for name, y in (("N", [N[i] for i in ids]), ("Z", [Z[i] for i in ids])):
        rows.append({"test": f"live fast-segment duration vs {name}", "population": "escalated jobs, all live runs", "n": len(ids),
                     "statistic": "spearman_rho", "value": spearman(d, y), "p_perm": perm_p(spearman, d, y)})
    stat = lambda flags, vals: diff_means(vals, flags)  # perm_p shuffles the values against the fixed admission flags
    for name, v in (("N", [N[i] for i in adm_items]), ("Z", [Z[i] for i in adm_items])):
        rows.append({"test": f"admitted minus background, mean {name}", "population": f"DIA+G Session-1 runs ({sum(adm_flag)} admitted)",
                     "n": len(adm_items), "statistic": "mean_difference", "value": stat(adm_flag, v), "p_perm": perm_p(stat, adm_flag, v)})
    with open(os.path.join(RES, "independence.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys())); w.writeheader()
        w.writerows({k: (f"{v:.6g}" if isinstance(v, float) else v) for k, v in r.items()} for r in rows)
    for r in rows:
        print(f"{r['test']:<42} n={r['n']:<4} {r['statistic']}={r['value']:+.3f} p={r['p_perm']:.3f}")


if __name__ == "__main__":
    main()
