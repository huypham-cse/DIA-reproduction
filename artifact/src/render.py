"""`make all` step 2 (revision 2): results/*.csv + summary.json -> manuscript/generated/*.tex (+ macros)."""
import csv, json, os, statistics as st
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.environ.get("P3_RES", os.path.join(ROOT, "results"))
GEN = os.environ.get("P3_GEN", os.path.join(os.path.dirname(ROOT), "manuscript", "generated"))
os.makedirs(GEN, exist_ok=True)


def rd(n):
    p = os.path.join(RES, n)
    return list(csv.DictReader(open(p))) if os.path.exists(p) else []


S = json.load(open(os.path.join(RES, "summary.json"))); C = S["config"]
M = {}
def mac(k, v): M[k] = v
def pct(x, d=1): return f"{100 * float(x):.{d}f}"
def f2(x, d=2): return f"{float(x):.{d}f}"
def w(name, text): open(os.path.join(GEN, name), "w").write(text)

SC = {"iid": "Iid", "burst": "Burst", "hardburst": "Hardburst", "markov": "Markov", "drift": "Drift", "promptdrift": "Promptdrift",
      "overload": "Overload", "tenant": "Tenant", "stress": "Stress", "inject": "Inject", "labelonly": "Labelonly"}
SL = {"iid": "i.i.d.", "burst": "Burst", "hardburst": "Hard burst", "markov": "Correlated", "drift": "Drift ($\\times$1.6)",
      "promptdrift": "Prompt drift", "overload": "Overload", "tenant": "Scarce slack", "stress": "Overrun stress", "inject": "LLM co-runner", "labelonly": "Label-only 14B"}
LIVEMAP_R = {"fifo": "fifo1", "edf": "edf_inline", "mean": "mean_budget", "hfb": "hfb", "dia": "dia", "dia_nosafe": "dia_nosafe", "hfb_safe": "hfb_safe"}
PO = {"fifo1": "Fifo", "edf_inline": "Accidk", "mean_budget": "Mean", "fast_only": "Fast", "idk_wc": "Idkwc", "idk_wc_bg": "Idkwcbg",
      "hfb": "Hfb", "dia": "Dia", "dia_r": "Diar", "dia_noadmit": "Noadmit", "dia_nobg": "Nobg", "dia_nodrift": "Nodrift",
      "dia_oneshot": "Oneshot", "dia_nosafe": "Nosafe", "hfb_safe": "Def"}
NM = {"fifo1": "FIFO (no isol.)", "edf_inline": "AccIDK-EDF", "mean_budget": "Mean-budget", "fast_only": "Fast-only", "idk_wc": "IDK-WC",
      "idk_wc_bg": "IDK-WC+BG", "hfb": "Hard-first BG", "hfb_safe": "\\DIA{} (default)", "dia": "\\DIA{}+G", "dia_r": "\\DIA{}+GR",
      "dia_noadmit": "\\DIA{}+G w/o admission", "dia_nobg": "\\DIA{}+G w/o BG lane", "dia_nodrift": "\\DIA{}+G w/o monitor",
      "dia_oneshot": "\\DIA{}+G w/o chunking", "dia_nosafe": "\\DIA{}+G w/o safe mode"}

# ---------------- configuration
for k, v in (("ThetaVal", f"{C['theta']:.4f}"), ("EscRatePct", pct(C["p_hat"])), ("QbarMs", f"{1000 * C['qbar']:.0f}"),
             ("ChunkK", str(C["chunk"])), ("AllowChunks", str(C["allow_chunks"])), ("AllowWC", str(C["allow_chunks_wc"])),
             ("QVal", f"{C['Q']:.3f}"), ("PVal", f"{C['P']:.2f}"), ("UsVal", f"{C['Q'] / C['P']:.3f}"),
             ("MChunks", str(int(C["Q"] // C["qbar"]))), ("TOneSlackMs", f"{1000 * (C['T1_slack'] or 0):.0f}"),
             ("CFastMs", f"{1000 * C['C_fast']:.0f}"), ("CBrakeMs", f"{1000 * C['C_brake']:.0f}"), ("PrecTargetPct", pct(C["precision_target"], 0)),
             ("AllowBeta", f2(C["allow_beta"])), ("DeltaVal", f2(C["delta"])), ("CusumH", f2(C["cusum_h"], 0)), ("NSeeds", str(C["n_seeds"])),
             ("HorizonS", f"{C['horizon_s']:.0f}"), ("TI", f2(C["T_I"])), ("TB", f2(C["brake_period"])), ("DB", f2(C["brake_deadline"])),
             ("DF", f2(C["fast_deadline"])), ("Dval", f2(C["decision_deadline"], 1)), ("ThetaL", f"{C['theta_large']:.3f}"),
             ("TTwoN", str(C["T2_n"])), ("TTwoX", str(C["T2_x"])), ("TTwoLowerPct", pct(C["T2_lower"])), ("SafeHold", f"{C['safe_hold']:.0f}"),
             ("TenantPct", pct(C["tenant_C"] / C["tenant_T"], 0)), ("StressF", f2(C["stress_factor"], 0)), ("StressLen", str(C["stress_len"])),
             ("StressEvery", str(C["stress_every"])), ("StressRe", pct(C["stress_reprefill"], 0)), ("PropEreq", f"{C['decision_deadline'] - C['commit_margin'] - C['C_fast']:.1f}"), ("DriftScale", f2(C["drift_chunk_scale"], 1)),
             ("BurstLen", str(C["burst_len"])), ("NumItems", str(S["n_items"])), ("ChunkMedMs", f"{1000 * C['chunk_med']:.0f}"),
             ("InsituMargin", f2(C.get("insitu_margin", 1.2), 1)), ("LiveReps", str(C.get("live_reps", 5))),
             ("LoadStart", f2(S["env"]["load_start"], 1)), ("LoadEnd", f2(S["env"]["load_end"], 1))):
    mac(k, v)
es = S["escalated_stats"]
mac("EscN", str(es["n"])); mac("EscLargeAccPct", pct(es["large_acc"])); mac("EscFastAccPct", pct(es["fast_acc"])); mac("EscLoAccPct", pct(es["lo_acc"]))
mac("NMed", str(es["N_med"])); mac("NMax", str(es["N_max"]))
if "chunk_vs_oneshot" in S:
    mac("ChunkLabelAgreePct", pct(S["chunk_vs_oneshot"]["label_agree"])); mac("ChunkNFormulaPct", pct(S["chunk_vs_oneshot"]["N_equal_formula"]))
if "labelonly" in S:
    mac("LoAccPct", pct(S["labelonly"]["acc"])); mac("LoMedMs", f"{1000 * S['labelonly']['med']:.0f}"); mac("LoMaxS", f2(S["labelonly"]["max"]))
cv = S["coverage"]; mac("CovSplits", str(cv["splits"])); mac("CovPct", pct(cv["covered"])); mac("CovNominalPct", pct(cv["nominal"], 1))
mac("CovLowerMedPct", pct(cv["lower_med"])); mac("CovNhat", ",".join(map(str, cv["nhat_values"])))
for s, d in S["drift_alarm"].items():
    mac(f"Alarm{SC[s]}N", str(len(d)))
    if d:
        mac(f"Alarm{SC[s]}Min", f"{min(d):.0f}"); mac(f"Alarm{SC[s]}Max", f"{max(d):.0f}")
mac("FalseAlarms", str(S["false_alarms"]))
for s, (a, u) in S["T2"]["by_scn"].items():
    mac(f"TTwoAdm{SC[s]}", str(a)); mac(f"TTwoUse{SC[s]}Pct", pct(u / a) if a else "--")

# ---------------- isolated traces table
tr = rd("trace_stats.csv"); tm = {r["model"]: r for r in tr}
mac("FastAccPct", pct(tm["qwen2.5:3b-instruct"]["acc"])); mac("LargeAccPct", pct(tm["qwen2.5:14b"]["acc"]))
mac("FastMedMs", f"{1000 * float(tm['qwen2.5:3b-instruct']['med']):.0f}"); mac("FastMaxMs", f"{1000 * float(tm['qwen2.5:3b-instruct']['max']):.0f}")
mac("LargeMedS", f2(tm["qwen2.5:14b"]["med"])); mac("LargeMaxS", f2(tm["qwen2.5:14b"]["max"])); mac("LargePnnS", f2(tm["qwen2.5:14b"]["p99"]))
w("tab_traces.tex", "\\begin{tabular}{@{}llrrrrrrr@{}}\\toprule\nModel & Role & $n$ & Acc.\\,(\\%) & Inval.\\,(\\%) & Med.\\,(s) & p99\\,(s) & Max\\,(s) & Cold\\,(s)\\\\\\midrule\n" +
  "".join(f"\\texttt{{{r['model']}}} & {r['role']} & {r['n']} & {pct(r['acc'])} & {pct(r['invalid'])} & {f2(r['med'], 3)} & {f2(r['p99'], 3)} & {f2(r['max'], 3)} & {f2(r['cold_med'])}\\\\\n" for r in tr) +
  "\\bottomrule\\end{tabular}\n")
ch = rd("chunking.csv")
for r in ch:
    if int(r["chunk"]) == C["chunk"]:
        mac("ChunkOverhead", f2(r["overhead"]))
it = {r["setting"]: r for r in rd("interference.csv")}
mac("FastConcMedMs", f"{1000 * float(it['fast with concurrent 14B']['med']):.0f}")

# ---------------- in-situ bounds table
if "sizing" in S:
    z = S["sizing"]; mx = z["insitu_max"]; iso_fast = float(tm["qwen2.5:3b-instruct"]["max"])
    iso_chunk = max(float(r["dur_max"]) for r in ch if int(r["chunk"]) == C["chunk"])
    rows = [("Brake (0.5B, 1 token)", "--", mx["brake"], z["C_brake"], "--"),
            ("Fast tier (3B)", iso_fast, mx["fast"], z["C_fast"], f"{1.1 * iso_fast:.3f}"),
            (f"14B chunk ($k={C['chunk']}$)", iso_chunk, mx["chunk"], z["qbar"], f"{1.1 * iso_chunk:.3f}")]
    t = "\\begin{tabular}{@{}lrrrr@{}}\\toprule\nSegment & Isolated max & In-situ max & In-situ bound & Isolated bound\\\\\\midrule\n"
    for a, b, c, d, e in rows:
        t += f"{a} & {b if b == '--' else f'{b:.3f}'} & {c:.3f} & {d:.3f} & {e}\\\\\n"
    w("tab_insitu.tex", t + "\\bottomrule\\end{tabular}\n")
    rat = [mx["fast"] / iso_fast, mx["chunk"] / iso_chunk, z["C_fast"] / (1.1 * iso_fast), z["qbar"] / (1.1 * iso_chunk)]
    mac("RatioLo", f"{min(rat):.1f}"); mac("RatioHi", f"{max(rat):.1f}")
    mac("InsituFastMaxMs", f"{1000 * mx['fast']:.0f}")
    mac("InsituBrakeMax", f"{mx['brake']:.3f}"); mac("InsituFastMax", f"{mx['fast']:.3f}"); mac("InsituChunkMax", f"{mx['chunk']:.3f}")
    mac("PrelimTOneOk", "passes" if z["round1_config_T1_ok"] else "fails")
    tt = rd("insitu_transitions.csv")
    t = "\\begin{tabular}{@{}llrrrr@{}}\\toprule\nSegment & Previous model & $n$ & Med.\\,(s) & p99\\,(s) & Max\\,(s)\\\\\\midrule\n"
    for r in tt:
        t += f"{r['kind']} & \\texttt{{{r['prev']}}} & {r['n']} & {f2(r['med'], 3)} & {f2(r['p99'], 3)} & {f2(r['max'], 3)}\\\\\n"
    w("tab_transitions.tex", t + "\\bottomrule\\end{tabular}\n")

# ---------------- main results
mn = rd("sim_main.csv"); key = {(r["scenario"], r["policy"]): r for r in mn}
for (sc_, po_), r_ in key.items():
    if sc_ == "tenant" and po_ in PO and float(r_["tenant_jobs"]) > 0:
        mac(f"TenantRate{PO[po_]}", pct(float(r_["tenant_miss"]) / float(r_["tenant_jobs"])))
large_commit_counts = dict.fromkeys(key, 0)
for row in rd("sim_raw.csv"):
    scenario_policy = row["scenario"], row["policy"]
    large_commit_counts[scenario_policy] += int(row["large_commits"])

def wrong_given_large(scenario, policy, row):
    return pct(row["wrong_large"]) if large_commit_counts[scenario, policy] else "N/A"

for (s, p), r in key.items():
    t = f"{SC[s]}{PO[p]}"
    mac("Useful" + t, pct(r["useful"])); mac("Miss" + t, r["hard_miss"]); mac("Wrong" + t, pct(r["wrong"])); mac("Fb" + t, pct(r["fallback"]))
    mac("Delta" + t, f"{100 * float(r['d_vs_dia']):+.1f}"); mac("WrongL" + t, wrong_given_large(s, p, r)); mac("MissSeeds" + t, r["miss_seeds"])
    mac("AbstUseful" + t, pct(r["abst_useful"])); mac("AbstWrong" + t, pct(r["abst_wrong"]))
    eo = int(r["ontime_guar"]) + int(r["ontime_bg"])
    mac("GuarShare" + t, pct(int(r["ontime_guar"]) / eo, 0) if eo else "0")
def ptxt(p):
    p = float(p); return "--" if p >= 0.999 else ("$<$.01" if p < 0.01 else f"{p:.2f}")
MAINP = ["fifo1", "edf_inline", "mean_budget", "fast_only", "hfb", "hfb_safe", "dia"]
MAINS = ["iid", "burst", "tenant", "overload", "stress"]
def main_table(scns, pols, name):
    t = ("\\begin{tabular}{@{}llrrrrrrr@{}}\\toprule\nScenario & Policy & Useful-correct\\,(\\%) [95\\% CI] & $\\Delta$ vs \\DIA{} [95\\% CI] & Wrong\\,(\\%) & Wrong$|$large\\,(\\%) & Hard misses & Tenant miss\\,(\\%) & $p_{\\mathrm{Holm}}$\\\\\\midrule\n")
    for s in scns:
        for i, p in enumerate(pols):
            r = key[(s, p)]
            miss = r["hard_miss"] if int(r["hard_miss"]) == 0 else f"\\textbf{{{r['hard_miss']}}}"
            dd = "--" if p == "hfb_safe" else f"{100 * float(r['d_vs_dia']):+.1f} [{100 * float(r['d_lo']):+.1f}, {100 * float(r['d_hi']):+.1f}]"
            tm = f"{100 * int(r['tenant_miss']) / int(r['tenant_jobs']):.1f}" if int(r["tenant_jobs"]) else "--"
            t += (f"{SL[s] if i == 0 else ''} & {NM[p]} & {pct(r['useful'])} [{pct(r['useful_lo'])}, {pct(r['useful_hi'])}] & {dd} & {pct(r['wrong'])} & "
                  f"{wrong_given_large(s, p, r)} & {miss} & {tm} & {ptxt(r['p_holm']) if r['in_family'] == '1' else '--'}\\\\\n")
        t += "\\midrule\n" if s != scns[-1] else ""
    w(name, t + "\\bottomrule\\end{tabular}\n")
main_table(MAINS, MAINP, "tab_main.tex")
CMS = ["iid", "burst", "tenant", "overload", "stress"]
t = "\\begin{tabular}{@{}l" + "r" * len(CMS) + "@{}}\\toprule\nPolicy & " + " & ".join(SL[x] for x in CMS) + "\\\\\\midrule\n"
for p in ["fifo1", "edf_inline", "mean_budget", "fast_only", "hfb", "hfb_safe", "dia"]:
    t += NM[p] + "".join(f" & {pct(key[(x, p)]['useful'])} ({key[(x, p)]['hard_miss']})" for x in CMS) + "\\\\\n"
w("tab_main_compact.tex", t + "\\bottomrule\\end{tabular}\n")
main_table(list(SC.keys())[:6], list(PO.keys()), "tab_main_full.tex")
main_table(list(SC.keys())[6:], list(PO.keys()), "tab_main_full2.tex")
ABL = ["hfb_safe", "hfb", "dia", "dia_r", "dia_noadmit", "dia_nobg", "dia_nodrift", "dia_oneshot", "dia_nosafe"]
AS = ["burst", "promptdrift", "tenant", "overload", "stress"]
t = "\\begin{tabular}{@{}l" + "rr" * len(AS) + "@{}}\\toprule\n & " + " & ".join(f"\\multicolumn{{2}}{{c}}{{{SL[s]}}}" for s in AS) + "\\\\\n"
t += "".join(f"\\cmidrule(lr){{{2 + 2 * i}-{3 + 2 * i}}}" for i in range(len(AS))) + "\nVariant" + " & Useful & Miss" * len(AS) + "\\\\\\midrule\n"
for p in ABL:
    t += NM[p] + "".join(f" & {pct(key[(s, p)]['useful'])} & {key[(s, p)]['hard_miss']}" for s in AS) + "\\\\\n"
w("tab_ablation.tex", t + "\\bottomrule\\end{tabular}\n")
# utility (mean +- bootstrap half-width); abstention rows omitted (abstention inactive: theta_L = 0)
ut = rd("utility.csv"); U = {(r["scenario"], r["policy"], r["w"]): r for r in ut}
US = ["iid", "burst", "overload"]; UP = ["fast_only", "mean_budget", "edf_inline", "hfb_safe", "dia"]
t = "\\begin{tabular}{@{}l" + "rrrr" * len(US) + "@{}}\\toprule\n & " + " & ".join(f"\\multicolumn{{4}}{{c}}{{{SL[s]}}}" for s in US) + "\\\\\n"
t += "".join(f"\\cmidrule(lr){{{2 + 4 * i}-{5 + 4 * i}}}" for i in range(len(US))) + "\nPolicy" + " & $w{=}1$ & 2 & 5 & 10" * len(US) + "\\\\\\midrule\n"
def ucell(s_, p, wv):
    r = U[(s_, p, str(wv))]; m = 100 * float(r["utility"]); hw = 100 * (float(r["u_hi"]) - float(r["u_lo"])) / 2
    return f"{m:.1f}$\\pm${hw:.1f}"
for p in UP:
    t += NM[p] + "".join(f" & {ucell(s_, p, wv)}" for s_ in US for wv in (1, 2, 5, 10)) + "\\\\\n"
w("tab_utility.tex", t + "\\bottomrule\\end{tabular}\n")
for wv in (2, 5, 10):
    for s_ in US:
        srt = sorted(UP, key=lambda p: -float(U[(s_, p, str(wv))]["utility"]))
        b1, b2 = U[(s_, srt[0], str(wv))], U[(s_, srt[1], str(wv))]
        verdict = NM[srt[0]] if float(b1["u_lo"]) > float(b2["u_hi"]) else f"a tie between {NM[srt[0]]} and {NM[srt[1]]}"
        mac(f"BestU{SC[s_]}W{['', '', 'two', '', '', 'five', '', '', '', '', 'ten'][wv]}", verdict)
# ---------------- figures
COL = {"fifo1": "gray!60", "edf_inline": "orange!70", "mean_budget": "red!55", "fast_only": "black!25", "idk_wc_bg": "teal!40",
       "hfb": "green!55!black", "dia": "blue!65", "dia_r": "cyan!60"}
FP = ["edf_inline", "mean_budget", "fast_only", "hfb", "dia", "dia_r"]
t = ("\\begin{tikzpicture}\\begin{axis}[ybar, bar width=3.6pt, width=\\textwidth, height=5.2cm, ymin=0, ylabel={Useful-correct (\\%)},\n"
     f"symbolic x coords={{{','.join(MAINS)}}}, xticklabels={{{','.join(SL[s].replace('$\\times$', 'x') for s in MAINS)}}}, xtick=data, xticklabel style={{font=\\scriptsize}},\n"
     "legend style={at={(0.5,1.03)},anchor=south,legend columns=6,font=\\scriptsize}, ymajorgrids, enlarge x limits=0.1, error bars/y dir=both, error bars/y explicit]\n")
for p in FP:
    t += f"\\addplot[fill={COL[p]},draw=black!70] coordinates {{" + " ".join(
        f"({s},{100 * float(key[(s, p)]['useful']):.2f}) +- (0,{100 * max(float(key[(s, p)]['useful']) - float(key[(s, p)]['useful_lo']), float(key[(s, p)]['useful_hi']) - float(key[(s, p)]['useful'])):.2f})" for s in MAINS) + "};\n"
t += "\\legend{" + ",".join(NM[p].replace("\\DIA{}", "DIA") for p in FP) + "}\n\\end{axis}\\end{tikzpicture}\n"
w("fig_useful.tex", t)
bs = rd("burst_sweep.csv")
BC = {"fifo1": ("gray", "diamond*"), "edf_inline": ("orange!80!black", "square*"), "mean_budget": ("red!80!black", "triangle*"),
      "hfb": ("green!50!black", "o"), "dia": ("blue!80!black", "*")}
t = ("\\begin{tikzpicture}\\begin{axis}[width=0.49\\textwidth, height=5cm, xlabel={Burst length (uncertain inputs)}, ylabel={Hard misses per run},\n"
     "legend style={font=\\scriptsize, at={(0.02,0.98)}, anchor=north west}, ymajorgrids, ymin=0]\n")
for p, (c, mk) in BC.items():
    t += f"\\addplot[color={c}, mark={mk}, thick] coordinates {{" + " ".join(f"({r['burst']},{float(r['misses']):.2f})" for r in bs if r["policy"] == p) + "};\n"
t += "\\legend{FIFO, AccIDK-EDF, Mean-budget, Hard-first BG, DIA}\n\\end{axis}\\end{tikzpicture}\n"
w("fig_burst.tex", t)
ss = rd("stress_sweep.csv")
SCOL = {"fifo1": ("gray", "diamond*"), "edf_inline": ("orange!80!black", "square*"), "mean_budget": ("red!80!black", "triangle*"),
        "hfb": ("green!50!black", "o"), "dia_nosafe": ("blue!45", "x"), "dia": ("blue!80!black", "*")}
t = ("\\begin{tikzpicture}\\begin{axis}[width=0.49\\textwidth, height=5cm, xlabel={Slowdown factor during stress windows}, ylabel={Hard misses per run},\n"
     "ymode=log, log origin=infty, legend columns=3, legend style={font=\\tiny, at={(0.5,1.03)}, anchor=south}, ymajorgrids]\n")
SCOL["hfb_safe"] = ("purple", "pentagon*")
for p, (c, mk) in SCOL.items():
    t += f"\\addplot[color={c}, mark={mk}, thick] coordinates {{" + " ".join(f"({r['factor']},{max(float(r['misses']), 0.1):.2f})" for r in ss if r["policy"] == p) + "};\n"
t += "\\legend{FIFO, AccIDK-EDF, Mean-budget, Hard-first BG, DIA w/o safe mode, DIA}\n\\end{axis}\\end{tikzpicture}\n"
w("fig_stress.tex", t)
for r in ss:
    if float(r["factor"]) == 4.0: mac(f"StressFour{PO[r['policy']]}", f"{float(r['misses']):.1f}")
qp = rd("qp_sweep.csv")
t = ("\\begin{tikzpicture}\\begin{axis}[width=0.49\\textwidth, height=5cm, xlabel={$U_s=Q/P$}, ylabel={Useful-correct (\\%), scarce slack},\n"
     "legend style={font=\\scriptsize, at={(0.98,0.02)}, anchor=south east}, ymajorgrids]\n")
for m, (c, mk) in {"1": ("blue!40", "o"), "2": ("blue!70", "square*"), "3": ("blue!100!black", "*")}.items():
    pts = sorted((float(r["Us"]), float(r["useful"]), r["T1_ok"]) for r in qp if r["m"] == m and r["scenario"] == "tenant")
    t += f"\\addplot[color={c}, mark={mk}, thick] coordinates {{" + " ".join(f"({a:.3f},{100 * b:.2f})" for a, b, _ in pts if _ == "1") + "};\n"
hb = float(key[("tenant", "hfb")]["useful"]) * 100
t += f"\\addplot[green!50!black, dashed, thick, domain=0.08:0.52] {{{hb:.2f}}};\n"
t += "\\legend{$m{=}1$, $m{=}2$, $m{=}3$, Hard-first BG}\n\\end{axis}\\end{tikzpicture}\n"
w("fig_qp.tex", t)
feas = [r for r in qp if r["T1_ok"] == "1"]
if feas:
    bt = max((r for r in feas if r["scenario"] == "tenant"), key=lambda r: float(r["useful"]))
    mac("QPBestTenant", pct(bt["useful"])); mac("QPBestUs", bt["Us"]); mac("QPBestM", bt["m"])
    mac("QPMaxUsFeasible", f"{max(float(r['Us']) for r in feas):.2f}")
# ---------------- splits
sp = rd("splits.csv")
if sp:
    for scn in ("iid", "burst", "tenant", "overload"):
        for pol in ("hfb", "dia", "edf_inline", "mean_budget"):
            xs = [float(r["useful"]) for r in sp if r["scenario"] == scn and r["policy"] == pol]
            if xs:
                xs.sort(); mac(f"Split{SC[scn]}{PO[pol]}", f"{100 * st.median(xs):.1f} [{100 * xs[int(0.025 * len(xs))]:.1f}, {100 * xs[int(0.975 * (len(xs) - 1))]:.1f}]")
                mac(f"SplitMiss{SC[scn]}{PO[pol]}", str(sum(int(r["misses"]) for r in sp if r["scenario"] == scn and r["policy"] == pol)))
    th = sorted({float(r["theta"]) for r in sp}); nh = sorted({int(r["nhat"]) for r in sp}); lo = sorted({float(r["lower"]) for r in sp})
    mac("SplitN", str(len({r["split"] for r in sp}))); mac("SplitTheta", f"{th[0]:.4f}--{th[-1]:.4f}"); mac("SplitNhat", ",".join(map(str, nh)))
    mac("SplitLower", f"{100 * lo[0]:.1f}--{100 * lo[-1]:.1f}")
    t = "\\begin{tabular}{@{}lrrrr@{}}\\toprule\nScenario & AccIDK-EDF & Mean-budget & Hard-first BG & \\DIA{}\\\\\\midrule\n"
    for scn in ("iid", "burst", "tenant", "overload"):
        t += SL[scn] + "".join(f" & {M.get(f'Split{SC[scn]}{PO[p]}', '--')} ({M.get(f'SplitMiss{SC[scn]}{PO[p]}', '--')})" for p in ("edf_inline", "mean_budget", "hfb", "dia")) + "\\\\\n"
    w("tab_splits.tex", t + "\\bottomrule\\end{tabular}\n")
# ---------------- live campaign
lr = rd("live_runs.csv")
if lr:
    camp = [r for r in lr if r["run"].startswith("camp_") or r["run"].startswith("r3camp_")]
    inj = [r for r in lr if r["run"].startswith("inj_") or r["run"].startswith("r3inj_")]
    LN = {"fifo": "FIFO", "edf": "AccIDK-EDF", "mean": "Mean-budget", "hfb": "Hard-first BG", "dia": "\\DIA{}+G$^\\ast$",
          "dia_nosafe": "\\DIA{}+G$^\\ast$, no safe", "hfb_safe": "\\DIA{}"}
    def ms(xs):
        xs = [float(x) for x in xs]; return f"{st.mean(xs):.1f}$\\pm${st.pstdev(xs):.1f}" if xs else "--"
    LRS = {(r["policy"], r["session"]): r for r in rd("live_response.csv")}
    def dutytxt(rs):
        ds = [float(r["safe_duty"]) for r in rs]
        return "n/a" if any(d < 0 for d in ds) else f"{100 * st.mean(ds):.1f}"
    def row(lab, rs, compact=False):
        f = lambda k: sum(int(r[k]) for r in rs)
        mb = max(float(r["max_resp_brake"]) for r in rs); mf = max(float(r["max_resp_fast"]) for r in rs)
        pr = LRS.get((rs[0]["policy"], rs[0]["session"])) if rs[0]["run"].split("_")[0] in ("camp", "r3camp") else None
        pbt = f"{float(pr['p99_brake']):.2f}" if pr else "--"; pft = f"{float(pr['p99_fast']):.2f}" if pr else "--"
        exc = f('over_brake') + f('over_fast') + f('over_chunk'); nseg = f('n_brake') + f('n_fast') + f('n_chunk')
        if compact:
            return (f"{lab} & {len(rs)} & {f('misses')} & {exc}/{nseg} & {dutytxt(rs)} & {pbt}/{mb:.2f} & {pft}/{mf:.2f} & {st.mean(float(r['useful']) for r in rs):.1f}\\\\\n")
        return (f"{lab} & {len(rs)} & {f('misses')} & {f('over_brake')}/{f('n_brake')} & {f('over_fast')}/{f('n_fast')} & {f('over_chunk')}/{f('n_chunk')} & "
                f"{dutytxt(rs)} & {pbt} / {mb:.2f} ({mb / C["brake_deadline"]:.2f}) & {pft} / {mf:.2f} & {ms(r['useful'] for r in rs)} & {ms(r['fallback'] for r in rs)} & {ms(r['wrong'] for r in rs)}\\\\\n")
    t = ("\\begin{tabular}{@{}lrrrrrrrrrrr@{}}\\toprule\nPolicy & Runs & Misses & $>C_B$ & $>C_F$ & $>\\bar q$ & Safe\\,(\\%) & $R_B$ p99 / max ($/D_B$) & $R_F$ p99 / max & Useful & Fallback & Wrong\\\\\\midrule\n")
    tc = ("\\begin{tabular}{@{}lrrrrrrr@{}}\\toprule\nPolicy & Runs & Miss & Exceed. & Safe\\% & $R_B$ & $R_F$ & Useful\\\\\\midrule\n")
    for sess, lab, pols in (("r2", "Session 1 (5 randomised runs per policy)", ("fifo", "edf", "mean", "hfb", "dia")),
                            ("r3", "Session 2 (5 randomised runs per policy)", ("hfb_safe", "hfb", "fifo"))):
        t += f"\\multicolumn{{12}}{{@{{}}l}}{{\\emph{{{lab}}}}}\\\\\n"
        tc += "\\multicolumn{8}{@{}l}{\\emph{" + lab.split(" (")[0] + "}}\\\\\n"
        for p in pols:
            rs = [r for r in camp if r["policy"] == p and r["session"] == sess]
            if not rs: continue
            t += row(LN[p], rs); tc += row(LN[p], rs, compact=True)
            tg = f"{'Live' if sess == 'r2' else 'LiveB'}{PO[LIVEMAP_R[p]]}"
            mac(tg + "Miss", str(sum(int(r["misses"]) for r in rs))); mac(tg + "Runs", str(len(rs)))
            mac(tg + "Useful", f"{st.mean(float(r['useful']) for r in rs):.1f}")
            mac(tg + "Over", str(sum(int(r["over_brake"]) + int(r["over_fast"]) + int(r["over_chunk"]) for r in rs)))
            mac(tg + "Duty", dutytxt(rs))
            mac(tg + "Safe", str(sum(int(r["safe_entries"]) for r in rs)))
            mac(tg + "RespB", f"{max(float(r['max_resp_brake']) for r in rs):.2f}"); mac(tg + "RespBp", f"{max(float(r['p99_resp_brake']) for r in rs):.2f}")
            mac(tg + "RespF", f"{max(float(r['max_resp_fast']) for r in rs):.2f}")
            mac(tg + "RespBFrac", f"{max(float(r['max_resp_brake']) for r in rs) / C['brake_deadline']:.2f}")
    t += "\\midrule\n\\multicolumn{12}{@{}l}{\\emph{Injected rogue client on the 14B model during $[40,80]$\\,s (A4 violated)}}\\\\\n"
    tc += "\\midrule\n\\multicolumn{8}{@{}l}{\\emph{Injected rogue 14B client during $[40,80]$\\,s}}\\\\\n"
    for sess, pols in (("r2", ("dia", "dia_nosafe", "hfb")), ("r3", ("hfb_safe", "hfb"))):
        for p in pols:
            rs = [r for r in inj if r["policy"] == p and r["session"] == sess]
            if not rs: continue
            t += row(LN[p] + (" (S1)" if sess == "r2" else " (S2)"), rs); tc += row(LN[p] + (" (S1)" if sess == "r2" else " (S2)"), rs, compact=True)
            tg = {("r2", "dia"): "InjDia", ("r2", "dia_nosafe"): "InjNosafe", ("r2", "hfb"): "InjHfb", ("r3", "hfb_safe"): "InjBDef", ("r3", "hfb"): "InjBHfb"}[(sess, p)]
            mac(tg + "Miss", str(sum(int(r["misses"]) for r in rs))); mac(tg + "Runs", str(len(rs)))
            mac(tg + "Safe", str(sum(int(r["safe_entries"]) for r in rs))); mac(tg + "Over", str(sum(int(r["over_chunk"]) + int(r["over_fast"]) + int(r["over_brake"]) for r in rs)))
            dets = [float(r["detect_s"]) for r in rs if float(r["detect_s"]) >= 0]
            mac(tg + "Detect", f"{st.mean(dets):.1f}" if dets else "--"); mac(tg + "Useful", f"{st.mean(float(r['useful']) for r in rs):.1f}")
            mac(tg + "Duty", dutytxt(rs)); mac(tg + "OverFast", str(sum(int(r["over_fast"]) for r in rs))); mac(tg + "OverBrake", str(sum(int(r["over_brake"]) for r in rs)))
            mac(tg + "OverChunk", str(sum(int(r["over_chunk"]) for r in rs)))
    w("tab_live_full.tex", t + "\\bottomrule\\end{tabular}\n"); w("tab_live.tex", tc + "\\bottomrule\\end{tabular}\n")
    mac("LiveTotalRuns", str(len(camp) + len(inj)))
    _d = [float(r["useful"]) for r in inj if r["policy"] == "hfb_safe" and r["session"] == "r3"]; _h = [float(r["useful"]) for r in inj if r["policy"] == "hfb" and r["session"] == "r3"]
    if _d and _h: mac("InjCostPct", f"{100 * (1 - st.mean(_d) / st.mean(_h)):.0f}")
    mac("LoadLiveMax", f"{max(float(r['load_mean']) for r in camp):.1f}"); mac("LoadLiveMin", f"{min(float(r['load_mean']) for r in camp):.1f}")
    mac("GpuLiveMean", f"{st.mean(float(r['gpu_mean']) for r in camp):.0f}")
    fm = sorted({x for r in camp for x in r["foreign_models"].split(";") if x})
    mac("ForeignModels", ", ".join(f"\\texttt{{{x}}}" for x in fm) if fm else "none")
    fd = rd("fidelity.csv")
    if fd:
        t = "\\begin{tabular}{@{}lrrrrrr@{}}\\toprule\n & \\multicolumn{2}{c}{Useful-correct} & \\multicolumn{2}{c}{Fallback} & \\multicolumn{2}{c}{Hard misses}\\\\\n\\cmidrule(lr){2-3}\\cmidrule(lr){4-5}\\cmidrule(lr){6-7}\nPolicy (mean of runs) & Live & Sim & Live & Sim & Live & Sim\\\\\\midrule\n"
        errs = []
        for p in ("fifo", "edf", "mean", "hfb", "dia"):
            rs = [r for r in fd if r["policy"] == p]
            if not rs: continue
            g = lambda k: st.mean(float(r[k]) for r in rs)
            t += f"{LN[p]} & {g('live_useful'):.1f} & {g('sim_useful'):.1f} & {g('live_fallback'):.1f} & {g('sim_fallback'):.1f} & {g('live_miss'):.1f} & {g('sim_miss'):.1f}\\\\\n"
            errs.append(abs(g("live_useful") - g("sim_useful")) / max(1, g("live_useful")))
        w("tab_fidelity.tex", t + "\\bottomrule\\end{tabular}\n")
        mac("FidUsefulErrMax", f"{100 * max(errs):.0f}")
if "coldstart_fast_max" in S:
    mac("ColdFastMax", f2(S["coldstart_fast_max"], 1))
if "contaminated" in S:
    mac("ContamBrakeMedMs", f"{1000 * S['contaminated']['brake_med']:.0f}"); mac("ContamFastMedMs", f"{1000 * S['contaminated']['fast_med']:.0f}")
cr = rd("contaminated_replay.csv")
if cr:
    cm = {r["policy"]: r for r in cr}
    for p in ("fast_only", "hfb", "dia", "edf_inline", "dia_nosafe"):
        if p in cm: mac(f"Contam{PO[p]}", f"{float(cm[p]['misses']):.1f}")
    t = "\\begin{tabular}{@{}lrr@{}}\\toprule\nPolicy & Hard misses & Useful-correct\\\\\\midrule\n" + "".join(
        f"{NM[r['policy']]} & {float(r['misses']):.1f} & {float(r['useful']):.1f}\\\\\n" for r in cr) + "\\bottomrule\\end{tabular}\n"
    w("tab_contam.tex", t)
# ---------------- revision outputs: timing region, tight configuration, promises, tenant trade-off, exceedances, margins
rg = rd("timing_region.csv")
if rg:
    cols = [("none", "no server (\\DIA{})"), ("m1_u20", "$m{=}1$, $U_s{=}0.2$"), ("m1_u35", "$m{=}1$, $0.35$"), ("m1_u50", "$m{=}1$, $0.5$"), ("m2_u35", "$m{=}2$, $0.35$"), ("m2_u50", "$m{=}2$, $0.5$")]
    t = "\\begin{tabular}{@{}l" + "r" * len(cols) + "@{}}\\toprule\n$T_I$ (s) & " + " & ".join(c for _, c in cols) + "\\\\\\midrule\n"
    for r in rg:
        t += f"{float(r['T_I']):.2f} & " + " & ".join((f"{float(r[k]):.1f}" if r[k] else "--") for k, _ in cols) + "\\\\\n"
    w("tab_region.tex", t + "\\bottomrule\\end{tabular}\n")
    rr = next(r for r in rg if float(r["T_I"]) == 1.5)
    mac("RegionNoServerTI", "1.3"); mac("RegionServerDB", rr["m1_u50"]); mac("RegionNoServerDB", rr["none"])
    r2 = next(r for r in rg if float(r["T_I"]) == 2.0)
    mac("RegionServerDBTwo", "%.1f" % float(r2["m1_u50"])); mac("RegionServerDBTwoMtwo", "%.1f" % float(r2["m2_u50"]))
rb = rd("timing_region_band.csv")
if rb:
    BU = (46, 47, 48, 49, 50)
    t = "\\begin{tabular}{@{}l" + "r" * len(BU) + "@{}}\\toprule\n$T_I$ (s) & " + " & ".join(f"$U_s{{=}}{u/100:.2f}$" for u in BU) + "\\\\\\midrule\n"
    for r in rb:
        cells = []
        for u in BU:
            vs = [float(r[f"m{mq}_u{u}"]) for mq in (1, 2) if r[f"m{mq}_u{u}"]]
            cells.append(f"{min(vs):.1f}" if vs else "--")
        t += f"{float(r['T_I']):.2f} & " + " & ".join(cells) + "\\\\\n"
    w("tab_region_band.tex", t + "\\bottomrule\\end{tabular}\n")
    def bandrng(T):
        r = next(x for x in rb if float(x["T_I"]) == T)
        vs = [float(r[f"m{mq}_u{u}"]) for u in (46, 47, 48) for mq in (1, 2) if r[f"m{mq}_u{u}"]]
        return f"{min(vs):.1f}--{max(vs):.1f}" if vs else "--"
    mac("BandTOne", bandrng(1.0)); mac("BandTOneFive", bandrng(1.5)); mac("BandTOneMin", bandrng(1.0).split("--")[0])
if "tight" in S:
    tg = S["tight"]; mac("TightTI", f"{tg['T_I']:.2f}"); mac("TightDB", f"{tg['D_B']:.1f}"); mac("TightServerOk", "passes" if tg["T1_server"] else "fails")
    tt = rd("tight_config.csv"); TT = {(r["scenario"], r["policy"]): r for r in tt}
    TS = ["iid", "burst", "overload", "stress"]; TP = ["fifo1", "edf_inline", "mean_budget", "fast_only", "hfb_safe", "dia"]
    for s_ in TS:  # Hard-first BG (no safe mode): reported in the text and in Table S11
        mac(f"Tight{SC[s_]}HfbMiss", TT[(s_, "hfb")]["misses"]); mac(f"Tight{SC[s_]}HfbUseful", pct(TT[(s_, "hfb")]["useful"]))
    t = "\\begin{tabular}{@{}l" + "rr" * len(TS) + "@{}}\\toprule\n & " + " & ".join(f"\\multicolumn{{2}}{{c}}{{{SL[s_]}}}" for s_ in TS) + "\\\\\n"
    t += "".join(f"\\cmidrule(lr){{{2 + 2 * i}-{3 + 2 * i}}}" for i in range(len(TS))) + "\nPolicy" + " & Useful & Misses" * len(TS) + "\\\\\\midrule\n"
    for p in TP[:4] + ["hfb"] + TP[4:]:
        lab = NM[p] + ("$^\\dagger$" if p == "dia" else "")
        t += lab + "".join(f" & {pct(TT[(s_, p)]['useful'])} & {TT[(s_, p)]['misses']}" for s_ in TS) + "\\\\\n"
        for s_ in TS:
            if p != "hfb":
                mac(f"Tight{SC[s_]}{PO[p]}Miss", TT[(s_, p)]["misses"]); mac(f"Tight{SC[s_]}{PO[p]}Useful", pct(TT[(s_, p)]["useful"]))
    w("tab_tight_full.tex", t + "\\bottomrule\\end{tabular}\n")
    t = "\\begin{tabular}{@{}l" + "r" * len(TS) + "@{}}\\toprule\nPolicy & " + " & ".join(SL[x] for x in TS) + "\\\\\\midrule\n"
    for p in TP:
        t += NM[p] + ("$^\\dagger$" if p == "dia" else "") + "".join(f" & {pct(TT[(x, p)]['useful'])} ({TT[(x, p)]['misses']})" for x in TS) + "\\\\\n"
    w("tab_tight.tex", t + "\\bottomrule\\end{tabular}\n")
if "robot_scaling" in S:
    ratios = [1 / row["scale"] for row in S["robot_scaling"]]
    mac("RobotRatioLo", f"{min(ratios):.0f}"); mac("RobotRatioHi", f"{max(ratios):.0f}")
    for r in S["robot_scaling"]:
        tag = {0.1: "A", 0.2: "B", 0.5: "C"}[r["D_B"]]
        mac(f"Robot{tag}Qbar", f"{1000 * r['qbar']:.0f}"); mac(f"Robot{tag}CF", f"{1000 * r['C_F']:.0f}"); mac(f"Robot{tag}CB", f"{1000 * r['C_B']:.0f}"); mac(f"Robot{tag}Scale", f"{r['scale']:.2f}")
# promises (per-admission bound): consumer metrics
for s_ in ("iid", "burst", "overload", "tenant"):
    r = key[(s_, "dia")]; h = key[(s_, "hfb_safe")]
    pr, kp, kc, es = int(r["promised"]), int(r["promise_kept"]), int(r["promise_kept_correct"]), int(r["escalated"])
    mac(f"Prom{SC[s_]}Pct", pct(pr / es)); mac(f"PromKept{SC[s_]}Pct", pct(kp / pr)); mac(f"PromKC{SC[s_]}Pct", pct(kc / pr))
    mac(f"Wait{SC[s_]}G", f2(r["unpromised_wait"])); mac(f"Wait{SC[s_]}Def", f2(h["unpromised_wait"]))
    mac(f"WaitRed{SC[s_]}Pct", f"{100 * (1 - float(r['unpromised_wait']) / float(h['unpromised_wait'])):.0f}")
r = key[("promptdrift", "dia")]
mac("WinAdm", r["win_adm"]); mac("WinKept", r["win_kept"]); mac("WinKeptPct", pct(int(r["win_kept"]) / max(1, int(r["win_adm"]))))
# tenant trade-off
if "qp_best" in S:
    qb = S["qp_best"]; P_ = qb["policies"]
    mac("QPBM", str(qb["m"])); mac("QPBUs", f"{qb['Us']:.2f}")
    for pol, tg in (("dia", "G"), ("dia_r", "GR"), ("hfb_safe", "Def")):
        mac(f"QPB{tg}Useful", pct(P_[pol]["useful"])); mac(f"QPB{tg}CI", f"[{pct(P_[pol]['lo'])}, {pct(P_[pol]['hi'])}]")
        mac(f"QPB{tg}TDone", f"{P_[pol]['tenant_done']:.0f}"); mac(f"QPB{tg}TMiss", pct(P_[pol]["tenant_miss_rate"])); mac(f"QPB{tg}TCI", f"[{pct(P_[pol]['t_lo'])}, {pct(P_[pol]['t_hi'])}]")
    mac("QPBTenantRatio", f"{P_['dia']['tenant_miss_rate'] / P_['hfb_safe']['tenant_miss_rate']:.1f}")
    pts = sorted((float(r["useful"]), float(r["tenant_miss"])) for r in qp if r["scenario"] == "tenant" and r["T1_ok"] == "1")
    t = ("\\begin{tikzpicture}\\begin{axis}[width=0.49\\textwidth, height=5cm, xlabel={Tenant deadline misses (\\%)}, ylabel={Useful-correct (\\%)},\n"
         "legend style={font=\\tiny, at={(0.98,0.02)}, anchor=south east}, ymajorgrids, xmajorgrids]\n")
    tj = 900.0 / C["tenant_T"]
    t += "\\addplot[only marks, mark=square*, blue!70] coordinates {" + " ".join(f"({100 * b / tj:.2f},{100 * a:.2f})" for a, b in pts) + "};\n"
    t += f"\\addplot[only marks, mark=*, mark size=3pt, purple] coordinates {{({100 * P_['hfb_safe']['tenant_miss_rate']:.2f},{100 * P_['hfb_safe']['useful']:.2f})}};\n"
    t += f"\\addplot[only marks, mark=triangle*, mark size=3pt, cyan!70!black] coordinates {{({100 * P_['dia_r']['tenant_miss_rate']:.2f},{100 * P_['dia_r']['useful']:.2f})}};\n"
    t += "\\legend{DIA+G (admissible $Q$/$P$), DIA (default), DIA+GR (best $Q$/$P$)}\n\\end{axis}\\end{tikzpicture}\n"
    w("fig_tenant.tex", t)
if "live_exceed" in S:
    for k_, v in S["live_exceed"].items():
        K = k_.capitalize()
        mac(f"Exc{K}X", str(v["x"])); mac(f"Exc{K}N", str(v["n"])); mac(f"Exc{K}Up", f"{100 * v['upper']:.2f}")
        mac(f"Exc{K}MTBV", f"{v['mtbv_s']:.0f}" if v["mtbv_s"] else "--")
lr2 = rd("live_response.csv")
for r in lr2:
    tg = {"fifo": "Fifo", "edf": "Accidk", "mean": "Mean", "hfb": "Hfb", "dia": "Dia", "hfb_safe": "Def"}[r["policy"]]
    mac(f"LiveResp{tg}Brake", f2(r["max_brake"])); mac(f"LiveResp{tg}BrakeFrac", f2(r["frac_brake"])); mac(f"LiveResp{tg}Fast", f2(r["max_fast"]))
for p in ("hfb", "hfb_safe", "dia"):
    mac(f"SimRespIid{PO[p]}", f2(key[("iid", p)]["max_brake"]))
cr2 = {r["policy"]: r for r in rd("contaminated_replay.csv")}
if "hfb_safe" in cr2: mac("ContamDef", f"{float(cr2['hfb_safe']['misses']):.1f}")
for r in rd("stress_sweep.csv"):
    if float(r["factor"]) == 4.0 and r["policy"] == "hfb_safe": mac("StressFourDef", f"{float(r['misses']):.1f}")
RSP = ["fifo1", "edf_inline", "mean_budget", "hfb", "hfb_safe", "dia"]; RSS = ["iid", "burst", "overload", "stress"]
t = "\\begin{tabular}{@{}l" + "rrrr" * len(RSS) + "@{}}\\toprule\n & " + " & ".join(f"\\multicolumn{{4}}{{c}}{{{SL[x]}}}" for x in RSS) + "\\\\\n"
t += "".join(f"\\cmidrule(lr){{{2 + 4 * i}-{5 + 4 * i}}}" for i in range(len(RSS))) + "\nPolicy" + " & $R_B$ p99 & max & $R_F$ p99 & max" * len(RSS) + "\\\\\\midrule\n"
for p in RSP:
    t += NM[p] + "".join(f" & {float(key[(x, p)]['p99_brake']):.2f} & {float(key[(x, p)]['max_brake']):.2f} & {float(key[(x, p)]['p99_fast']):.2f} & {float(key[(x, p)]['max_fast']):.2f}" for x in RSS) + "\\\\\n"
w("tab_resp_sim.tex", t + "\\bottomrule\\end{tabular}\n")
# ---- round-3 additions: charged promise metric, forecast baseline, bandwidth condition, MTBV, T_safe, tight utilisation
import math as _m
_mm = max(1, int(C['Q'] // C['qbar']))
mac("UsThreshZero", f"{_m.ceil(C['allow_chunks'] / _mm) * _mm * C['qbar'] / (C['decision_deadline'] - C['commit_margin']):.2f}")
ts_ = rd("tsafe_sweep.csv")
t = "\\begin{tabular}{@{}lrrrrrr@{}}\\toprule\n$T_{\\mathrm{safe}}$ (s) & \\multicolumn{3}{c}{Overrun stress} & \\multicolumn{3}{c}{i.i.d.}\\\\\n\\cmidrule(lr){2-4}\\cmidrule(lr){5-7} & Misses & Useful\\,\\% & Safe\\,\\% & Misses & Useful\\,\\% & Safe\\,\\%\\\\\\midrule\n"
for h_ in (5.0, 10.0, 20.0, 40.0):
    a_ = next(r for r in ts_ if float(r["hold"]) == h_ and r["scenario"] == "stress"); b_ = next(r for r in ts_ if float(r["hold"]) == h_ and r["scenario"] == "iid")
    t += f"{h_:.0f} & {a_['misses']} & {pct(a_['useful'])} & {pct(a_['duty'])} & {b_['misses']} & {pct(b_['useful'])} & {pct(b_['duty'])}\\\\\n"
w("tab_tsafe.tex", t + "\\bottomrule\\end{tabular}\n")
mac("UsThresh", f"{_m.ceil(C['allow_chunks'] / max(1, int(C['Q'] // C['qbar']))) * max(1, int(C['Q'] // C['qbar'])) * C['qbar'] / (C['decision_deadline'] - C['commit_margin'] - C['C_fast']):.2f}")
for s_ in ("iid", "burst", "overload", "promptdrift"):
    g, d = key[(s_, "dia")], key[(s_, "hfb_safe")]
    mac(f"CW{SC[s_]}GNever", f2(g["nopromise_wait"])); mac(f"CW{SC[s_]}G", f2(g["charged_wait"])); mac(f"CW{SC[s_]}Def", f2(d["nopromise_wait"])); mac(f"CW{SC[s_]}FC", f2(d["fc_charged_wait"]))
    mac(f"CWRed{SC[s_]}G", f"{100 * (1 - float(g['charged_wait']) / float(d['nopromise_wait'])):.0f}")
    mac(f"CWRed{SC[s_]}FC", f"{100 * (1 - float(d['fc_charged_wait']) / float(d['nopromise_wait'])):.0f}")
    pr, kp = int(g["promised"]), int(g["promise_kept"]); fc, fk = int(d["forecast"]), int(d["fc_kept"]); es = int(d["escalated"])
    mac(f"Broken{SC[s_]}Pct", pct((pr - kp) / pr) if pr else "--"); mac(f"FC{SC[s_]}Pct", pct(fc / es)); mac(f"FCKept{SC[s_]}Pct", pct(fk / fc) if fc else "--")
nd = key[("promptdrift", "dia_nodrift")]; mac("CWPromptdriftNodrift", f2(nd["charged_wait"]))
le = S.get("live_exceed", {})
if "all" in le:
    mac("ExcAllX", str(le["all"]["x"])); mac("ExcAllN", str(le["all"]["n"])); mac("ExcAllMTBVlow", f"{le['all']['mtbv_s']:.0f}")
    mac("ExcAllMTBVpt", f"{le['all']['mtbv_point']:.0f}" if le["all"]["mtbv_point"] else "--")
    mac("ExcAllRate", f"{le['all']['per_s']:.2f}"); mac("ExcLiveHours", f"{le['all']['n'] / le['all']['per_s'] / 3600:.2f}")
for r in rd("tsafe_sweep.csv"):
    tag = {5.0: "Five", 10.0: "Ten", 20.0: "Twenty", 40.0: "Forty"}[float(r["hold"])]
    mac(f"TS{tag}{SC[r['scenario']]}Miss", r["misses"]); mac(f"TS{tag}{SC[r['scenario']]}Useful", pct(r["useful"])); mac(f"TS{tag}{SC[r['scenario']]}Duty", pct(r["duty"]))
for r in rd("tight_config.csv"):
    if r["policy"] == "dia" and r["scenario"] == "iid": mac("TightUtilG", f"{float(r['bound_util']):.2f}")
    if r["policy"] == "fast_only": mac(f"Tight{SC[r['scenario']]}FastMiss", r["misses"])
mac("SafeDutyIidDef", pct(key[("iid", "hfb_safe")]["safe_duty"])); mac("SafeDutyStressDef", pct(key[("stress", "hfb_safe")]["safe_duty"]))
mac("SafeDutyInjectDef", pct(key[("inject", "hfb_safe")]["safe_duty"]))
# ---------------- revision additions: D1 monitor sensitivity (A1), finish-bound check (A6), independence (A8), tail fidelity (A15)
fb = S["finish_bound_check"]; NOM = ("iid", "burst", "markov", "overload")
mac("FBNomWithin", str(sum(fb[s]["within_allow"] for s in NOM))); mac("FBNomLate", str(sum(fb[s]["late"] for s in NOM)))
mac("FBStressWithin", str(fb["stress"]["within_allow"])); mac("FBStressLate", str(fb["stress"]["late"]))
NOOV = [s for s in fb if fb[s]["overruns"] == 0]; OV = [s for s in fb if fb[s]["overruns"] > 0]
mac("FBNoOverrunScn", str(len(NOOV))); mac("FBNoOverrunWithin", str(sum(fb[s]["within_allow"] for s in NOOV)))
mac("FBNoOverrunLate", str(sum(fb[s]["late"] for s in NOOV)))
mac("FBOverrunWithin", str(sum(fb[s]["within_allow"] for s in OV))); mac("FBOverrunLate", str(sum(fb[s]["late"] for s in OV)))
OH = {r["quantity"]: r for r in rd("overheads.csv")}
for key, tag in (("dispatch_gap_s", "DispGap"), ("commit_delay_s", "CommitDelay")):
    mac(f"{tag}N", OH[key]["n"]); mac(f"{tag}Runs", OH[key]["runs"])
    mac(f"{tag}MaxMs", f"{1000 * float(OH[key]['max']):.2f}"); mac(f"{tag}PninetyNineMs", f"{1000 * float(OH[key]['p99']):.2f}")
mac("CommitMarginMs", f"{1000 * C['commit_margin']:.0f}")
IND = rd("independence.csv")
for nm, r in zip(("IndIsoN", "IndIsoZ", "IndLiveN", "IndLiveZ", "IndAdmN", "IndAdmZ"), IND):
    mac(nm + "Val", f"{float(r['value']):+.2f}"); mac(nm + "P", f"{float(r['p_perm']):.2f}"); mac(nm + "Cnt", r["n"])
mac("IndMaxAbsRho", f"{max(abs(float(r['value'])) for r in IND if r['statistic'] == 'spearman_rho'):.3f}")
mac("IndMinP", f"{min(float(r['p_perm']) for r in IND):.3f}")
t = "\\begin{tabular}{@{}p{0.36\\textwidth}p{0.26\\textwidth}rrr@{}}\\toprule\nAssociation & Population & $n$ & Value & $p$\\\\\\midrule\n"
for r in IND:
    stat = "$\\rho_s=" if r["statistic"] == "spearman_rho" else "$\\Delta="
    t += f"{r['test']} & {r['population']} & {r['n']} & {stat}{float(r['value']):+.3f}$ & {float(r['p_perm']):.3f}\\\\\n"
w("tab_independence.tex", t + "\\bottomrule\\end{tabular}\n")
TL = rd("fidelity_tails.csv")
t = ("\\begin{tabular}{@{}llrcccc@{}}\\toprule\nSession & Policy & Runs & $p_{95}$ brake & $p_{95}$ fast & max brake & mean brake seg.\\\\"
     "& & & live/cal./own & live/cal./own & live/cal. & live\\\\\\midrule\n")
for ses, pol in sorted({(r["session"], r["policy"]) for r in TL}):
    rs = [r for r in TL if (r["session"], r["policy"]) == (ses, pol)]
    def m(k): return f"{st.mean(float(r[k]) for r in rs):.2f}"
    def mx(k): return f"{max(float(r[k]) for r in rs):.2f}"
    t += (f"{'1' if ses == 'r2' else '2'} & {NM[LIVEMAP_R[pol]]} & {len(rs)} & {m('live_p95_brake')}/{m('sim_p95_brake')}/{m('od_p95_brake')} & "
          f"{m('live_p95_fast')}/{m('sim_p95_fast')}/{m('od_p95_fast')} & {mx('live_max_brake')}/{mx('sim_max_brake')} & {st.mean(float(r['live_mean_brake']) for r in rs):.3f}\\\\\n")
w("tab_fid_tails.tex", t + "\\bottomrule\\end{tabular}\n")
mac("FidTailRuns", str(len(TL)))
for pol in sorted({r["policy"] for r in TL}):  # per-policy mean of the per-run p99 response times, live vs simulated
    rs = [r for r in TL if r["policy"] == pol]; tag = PO[LIVEMAP_R[pol]]
    for kind in ("brake", "fast"):
        mac(f"FidTail{tag}{kind.capitalize()}Live", f2(st.mean(float(r[f'live_p95_{kind}']) for r in rs)))
        mac(f"FidTail{tag}{kind.capitalize()}Sim", f2(st.mean(float(r[f'sim_p95_{kind}']) for r in rs)))
        mac(f"FidTail{tag}{kind.capitalize()}Own", f2(st.mean(float(r[f'od_p95_{kind}']) for r in rs)))
    mac(f"FidTail{tag}BrakeSeg", f"{st.mean(float(r['live_mean_brake']) for r in rs):.3f}")
# Own-duration replay, comparing session/policy means of per-run quantiles.
groups = {}
for row in TL:
    if row["policy"] != "edf":
        groups.setdefault((row["session"], row["policy"]), []).append(row)
for kind in ("brake", "fast"):
    errors = [
        abs(st.mean(float(r[f"od_p95_{kind}"]) - float(r[f"live_p95_{kind}"]) for r in rows))
        for rows in groups.values()
    ]
    mac(f"FidTailOwnOther{kind.capitalize()}MaxDiff", f2(max(errors), 3))
CM = S["calib_regime_medians"]
mac("CalibBrakeMedEdf", f"{CM['edf']['brake']:.3f}"); mac("CalibBrakeMedDia", f"{CM['dia']['brake']:.3f}")
mac("CalibFastMedEdf", f"{CM['edf']['fast']:.3f}"); mac("CalibFastMedDia", f"{CM['dia']['fast']:.3f}")
mac("CalibBrakeMeanPooled", f"{S['calib_pooled_mean']['brake']:.3f}"); mac("CalibFastMeanPooled", f"{S['calib_pooled_mean']['fast']:.3f}")
ISO = [r for r in TL if r["policy"] in ("dia", "hfb", "hfb_safe", "mean")]
mac("FidTailIsoMaxDiff", f2(max(abs(float(r[f"sim_p95_{k}"]) - float(r[f"live_p95_{k}"])) for r in ISO for k in ("brake", "fast"))))
mac("FidTailIsoMeanDiff", f2(st.mean(abs(float(r[f"sim_p95_{k}"]) - float(r[f"live_p95_{k}"])) for r in ISO for k in ("brake", "fast"))))
mac("FidTailMaxBrakeLive", f2(max(float(r["live_max_brake"]) for r in TL))); mac("FidTailMaxBrakeSim", f2(max(float(r["sim_max_brake"]) for r in TL)))
mac("FidTailMaxFastLive", f2(max(float(r["live_max_fast"]) for r in TL))); mac("FidTailMaxFastSim", f2(max(float(r["sim_max_fast"]) for r in TL)))
MS = rd("monitor_sensitivity.csv")
t = ("\\begin{tabular}{@{}lrrrrrr@{}}\\toprule\nScenario & \\multicolumn{2}{c}{Useful (\\%)} & \\multicolumn{2}{c}{Promises} & "
     "\\multicolumn{2}{c}{Kept}\\\\ & Before & Promise only & Before & Promise only & Before & Promise only\\\\\\midrule\n")
for r in MS:
    if r["scenario"] in SL:
        t += (f"{SL[r['scenario']]} & {pct(r['useful_old'])} & {pct(r['useful_new'])} & {r['promised_old']} & {r['promised_new']} & "
              f"{r['promise_kept_old']} & {r['promise_kept_new']}\\\\\n")
w("tab_monitor_sens.tex", t + "\\bottomrule\\end{tabular}\n")
msx = {r["scenario"]: r for r in MS}
mac("MonFalseOld", msx["false_alarms_all_nominal"]["alarms_old"]); mac("MonFalseNew", msx["false_alarms_all_nominal"]["alarms_new"])
for s, tag in (("drift", "Drift"), ("promptdrift", "Promptdrift")):
    mac(f"MonAlarms{tag}Old", msx[s]["alarms_old"]); mac(f"MonAlarms{tag}New", msx[s]["alarms_new"])
mac("MonMaxUsefulShiftPts", msx["max_useful_shift_pts"]["alarms_new"])
_cells = msx["changed_cells"]["alarms_new"].split(";") if msx["changed_cells"]["alarms_new"] else []
assert all(c.startswith("drift:") for c in _cells), f"D1 changed cells outside the synthetic drift: {_cells}"  # text says drift only
mac("MonChangedCells", str(len(_cells)))
HW = {3.0: "Three", 4.0: "Four", 5.0: "Five", 6.0: "Six", 8.0: "Eight"}
HR = rd("monitor_h_sweep.csv")
t = ("\\begin{tabular}{@{}rcccc@{}}\\toprule\n$h$ & Drift: alarms, delay (s) & Prompt drift: alarms, delay (s) & False alarms & Alarms before shift\\\\\\midrule\n")
for r in HR:
    def dl(sc): return f"{r[sc + '_alarms']}/{r[sc + '_runs']}, {float(r[sc + '_delay_min']):.0f}--{float(r[sc + '_delay_max']):.0f}" if r[sc + "_alarms"] != "0" else f"0/{r[sc + '_runs']}"
    t += f"{float(r['h']):g} & {dl('drift')} & {dl('promptdrift')} & {r['false_alarm_runs']}/{r['nominal_runs']} & {r['early_alarm_runs']}\\\\\n"
    hw = HW[float(r["h"])]
    mac(f"MonH{hw}False", r["false_alarm_runs"]); mac(f"MonH{hw}Early", r["early_alarm_runs"])
    mac(f"MonH{hw}DriftMin", f"{float(r['drift_delay_min']):.0f}"); mac(f"MonH{hw}DriftMax", f"{float(r['drift_delay_max']):.0f}")
w("tab_monitor_h.tex", t + "\\bottomrule\\end{tabular}\n")
mac("MonHNominalRuns", HR[0]["nominal_runs"])
_old = msx["drift_alarm_delay_s"]["alarms_old"].split("..")  # pre-D1 monitor, fed by background completions too
mac("MonDriftDelayOldMin", f"{float(_old[0]):.0f}"); mac("MonDriftDelayOldMax", f"{float(_old[1]):.0f}")
mac("MonHMinClean", f"{min(float(r['h']) for r in HR if r['false_alarm_runs'] == '0' and r['early_alarm_runs'] == '0'):g}")
# ---------------- Session 3 (PLAN A23): load sweep and chunk-size sweep on a second Apple M5 Max (results/live3_*.csv)
import glob as _glob
_L3 = sorted(p for p in _glob.glob(os.path.join(RES, "traces", "live3", "B-*")) if os.path.isdir(p))
assert len(_L3) == 1, f"expected one load-sweep folder, found {_L3}"  # numbers are per machine and never pooled
_mid = os.path.basename(_L3[0])[2:]
_env = json.load(open(os.path.join(_L3[0], "env.json")))[-1]
mac("SesThreeMemGB", f"{_env['mem_bytes'] / 2**30:.0f}"); mac("SesThreeOllama", _env["ollama_version"])
mac("SesThreeMacOS", _env["os"].split("-")[1])
_szB = json.load(open(os.path.join(_L3[0], "sizing.json"))); _sz2 = json.load(open(os.path.join(RES, "traces", "live2", "sizing.json")))
mac("SesThreeCB", f"{_szB['C_brake']:.3f}"); mac("SesThreeCF", f"{_szB['C_fast']:.3f}"); mac("SesThreeQbar", f"{_szB['qbar']:.3f}")
_rat = [_szB[k] / _sz2[k] for k in ("C_brake", "C_fast", "qbar")]
mac("SesThreeBoundRatioLo", f"{min(_rat):.2f}"); mac("SesThreeBoundRatioHi", f"{max(_rat):.2f}")
_lv = json.load(open(os.path.join(_L3[0], "levels.json")))
mac("SesThreeDBmin", f"{_lv['L4']['DB_min']:.2f}"); mac("SesThreeDBgen", f"{_lv['L1']['brake_deadline']:.2f}")
B3 = rd(f"live3_B-{_mid}_runs.csv"); B3s = {(r["group"], r["policy"]): r for r in rd(f"live3_B-{_mid}_summary.csv")}
_nom = [r for r in B3 if r["group"] in ("L1", "L2", "L3", "L4")]
mac("SesThreeRunsPerLevel", str(sum(1 for r in _nom if r["group"] == "L1" and r["policy"] == "hfb_safe")))
mac("SesThreeNomMiss", str(sum(int(r["misses"]) for r in B3 if r["group"] != "tightinj")))
mac("SesThreeNomOver", str(sum(int(r["over_brake"]) + int(r["over_fast"]) + int(r["over_chunk"]) for r in _nom)))
_segs = 0
for r in _nom:
    with open(os.path.join(_L3[0], f"run_{r['run']}.jsonl")) as f:
        _segs += sum(1 for l in f if '"e": "seg"' in l)
mac("SesThreeNomSegs", f"{_segs:,}"); mac("SesThreeNomRuns", str(len(_nom)))
_mds = 0.0  # background load on the second machine (telemetry top-process samples), reported in Threats
for r in B3:
    with open(os.path.join(_L3[0], f"run_{r['run']}.jsonl")) as f:
        for l in f:
            if '"e": "telemetry"' in l:
                _mds = max([_mds] + [c for row in json.loads(l)["rows"] for c, pname in row.get("top", []) if "mds_stores" in pname])
mac("SesThreeMdsMaxPct", f"{_mds:.0f}")
mac("SesThreeNomSafe", str(sum(int(r["safe_entries"]) for r in _nom if r["policy"] == "hfb_safe")))
mac("SesThreeNomMaxBrake", f2(max(float(r["max_resp_brake"]) for r in _nom)))
_inj = {p: [r for r in B3 if r["group"] == "tightinj" and r["policy"] == p] for p in ("hfb_safe", "hfb")}
mac("SesThreeInjRuns", str(len(_inj["hfb"])))
for p, tg in (("hfb_safe", "Def"), ("hfb", "Hfb")):
    rs = sorted(_inj[p], key=lambda r: r["run"])
    mac(f"SesThreeInj{tg}Miss", str(sum(int(r["misses"]) for r in rs)))
    mac(f"SesThreeInj{tg}MissList", ", ".join(r["misses"] for r in rs))
    mac(f"SesThreeInj{tg}Useful", f"{st.mean(float(r['useful']) for r in rs):.1f}")
    mac(f"SesThreeInj{tg}POneBrakeLo", f2(min(float(r["p99_resp_brake"]) for r in rs))); mac(f"SesThreeInj{tg}POneBrakeHi", f2(max(float(r["p99_resp_brake"]) for r in rs)))
    mac(f"SesThreeInj{tg}OverChunk", str(sum(int(r["over_chunk"]) for r in rs)))
    mac(f"SesThreeInj{tg}Safe", str(sum(int(r["safe_entries"]) for r in rs)))
mac("SesThreeInjCostPct", f"{100 * (1 - st.mean(float(r['useful']) for r in _inj['hfb_safe']) / st.mean(float(r['useful']) for r in _inj['hfb'])):.0f}")
_pairs = {r["run"].rsplit("_", 1)[1]: int(r["misses"]) for r in _inj["hfb"]}
mac("SesThreeInjPairsFewer", str(sum(1 for r in _inj["hfb_safe"] if int(r["misses"]) < _pairs[r["run"].rsplit("_", 1)[1]])))
mac("LiveAllRuns", str(int(M["LiveTotalRuns"]) + len(B3) + len(rd(f"live3_C-{_mid}_runs.csv"))))
t = ("\\begin{tabular}{@{}lccccccc@{}}\\toprule\n & & & Hard-only & \\multicolumn{2}{c}{\\DIA{}} & \\multicolumn{2}{c}{Hard-first BG}\\\\"
     "\\cmidrule(lr){5-6}\\cmidrule(lr){7-8}\nLevel & $T_I$ (s) & $D_B$ (s) & misses & misses & useful & misses & useful\\\\\\midrule\n")
for g in ("L1", "L2", "L3", "L4", "tightinj"):
    d_, h_ = B3s[(g, "hfb_safe")], B3s[(g, "hfb")]; ho = B3s.get((f"hardonly_{g}", "fast_only"))
    nm = "L4 + co-runner" if g == "tightinj" else g
    t += (f"{nm} & {float(d_['T_I']):g} & {float(d_['brake_deadline']):.2f} & {ho['misses'] if ho else '--'} & {d_['misses']} & {float(d_['useful_mean']):.1f} & "
          f"{h_['misses']} & {float(h_['useful_mean']):.1f}\\\\\n")
w("tab_live3.tex", t + "\\bottomrule\\end{tabular}\n")
C3 = rd(f"live3_C-{_mid}_summary.csv")
_szC = {int(s["k"]): json.load(open(os.path.join(RES, "traces", "live3", f"C-{_mid}", f"k{s['k']}", "sizing.json"))) for s in C3}
t = ("\\begin{tabular}{@{}rcccccccccc@{}}\\toprule\n$k$ & $\\hat n$ & $N$ med./max & First chunk & Later chunk & Escalation & $\\qbar$ & $C_B$ & $C_F$ & min.\\ $D_B$ & Misses\\\\"
     " & & & med.\\ (s) & med.\\ (s) & med.\\ (s) & (s) & (s) & (s) & (s) & (runs)\\\\\\midrule\n")
for s in C3:
    k = int(s["k"]); KW = {4: "Four", 8: "Eight", 16: "Sixteen"}[k]
    t += (f"{k} & {s['nhat']} & {s['N_med']}/{s['N_max']} & {float(s['first_chunk_med']):.2f} & {float(s['later_chunk_med']):.2f} & {float(s['esc_time_med']):.2f} & "
          f"{float(s['qbar']):.3f} & {float(s['C_brake']):.3f} & {float(s['C_fast']):.3f} & {float(s['DBmin_TI0.75']):.2f} & {s['misses']} ({s['runs']})\\\\\n")
    mac(f"KSw{KW}Qbar", f2(s["qbar"])); mac(f"KSw{KW}DBmin", f2(s["DBmin_TI0.75"])); mac(f"KSw{KW}Esc", f2(s["esc_time_med"]))
    mac(f"KSw{KW}EscPct", f"{100 * (float(s['esc_time_vs_kmax']) - 1):.0f}"); mac(f"KSw{KW}First", f2(s["first_chunk_med"]))
    mac(f"KSw{KW}Later", f2(s["later_chunk_med"])); mac(f"KSw{KW}SizedDB", f"{_szC[k]['sized']['brake_deadline']:g}")
w("tab_live3_chunk.tex", t + "\\bottomrule\\end{tabular}\n")
mac("KSwMisses", str(sum(int(s["misses"]) for s in C3))); mac("KSwRuns", str(sum(int(s["runs"]) for s in C3)))
mac("KSwRegionTIs", ", ".join(k[len("DBmin_TI"):] for k in C3[0] if k.startswith("DBmin_TI")))
assert len({float(s[k]) for s in C3 for k in s if k.startswith("DBmin_TI")} - {float(s["DBmin_TI0.75"]) for s in C3}) == 0  # text: same for every T_I
# full Session 3 record for the supplement: level configurations, every group, every run
_PN = {"hfb_safe": "\\DIA{}", "hfb": "Hard-first BG", "fast_only": "Hard-only"}
t = ("\\begin{tabular}{@{}lcccccccccccc@{}}\\toprule\nLevel & Slack & $T_I$ & $T_B=D_B$ & $D_F$ & $D$ & $C_B$ & $C_F$ & $\\qbar$ & $k$ & $\\hat n$ & $T_{\\mathrm{safe}}$ & Horizon\\\\"
     " & factor & (s) & (s) & (s) & (s) & (s) & (s) & (s) & & (chunks) & (s) & (s)\\\\\\midrule\n")
for n, c in _lv.items():
    t += (f"{n} & {c['slack_factor']:g} & {c['T_I']:g} & {c['brake_deadline']:.2f} & {c['fast_deadline']:g} & {c['decision_deadline']:g} & {c['C_brake']:.3f} & "
          f"{c['C_fast']:.3f} & {c['qbar']:.3f} & {c['chunk']} & {c['allow_chunks']} & {c['safe_hold']:g} & {c['horizon_s']:g}\\\\\n")
w("tab_live3_levels.tex", t + "\\bottomrule\\end{tabular}\n")
t = ("\\begin{tabular}{@{}llrccrrcrrcc@{}}\\toprule\nGroup & Design & Runs & $T_I$ (s) & $D_B$ (s) & Misses & Exceed. & Useful (mean $\\pm$ sd) & Jobs & Safe & max $R_B$ (s) & max $R_F$ (s)\\\\\\midrule\n")
for r in rd(f"live3_B-{_mid}_summary.csv"):
    t += (f"{r['group'].replace('_', ' ')} & {_PN[r['policy']]} & {r['runs']} & {float(r['T_I']):g} & {float(r['brake_deadline']):.2f} & {r['misses']} & {r['overruns']} & "
          f"{float(r['useful_mean']):.1f} $\\pm$ {float(r['useful_sd']):.1f} & {float(r['jobs_mean']):.1f} & {r['safe_entries']} & {f2(r['max_resp_brake'], 3)} & {f2(r['max_resp_fast'], 3)}\\\\\n")
w("tab_live3_groups.tex", t + "\\bottomrule\\end{tabular}\n")
def _runrow(r, first):
    return (f"{first} & {r['jobs']} & {r['misses']} & {r['miss_brake']} & {r['over_brake']}/{r['over_fast']}/{r['over_chunk']} & {r['useful']} & {r['wrong']} & {r['fallback']} & "
            f"{r['esc_large']} & {r['safe_entries']} & {f2(r['p99_resp_brake'], 3)}/{f2(r['max_resp_brake'], 3)} & {f2(r['p99_resp_fast'], 3)}/{f2(r['max_resp_fast'], 3)} & "
            f"{r['n_chunk']} & {f2(r['chunk_med'], 3) if r['chunk_med'] else '--'}/{f2(r['chunk_max'], 3) if r['chunk_max'] else '--'}\\\\\n")
_R1 = ["Misses", "Brake", "Exceed.", "Useful", "Wrong", "Fall-", "Large", "Safe", "$R_B$ (s)", "$R_F$ (s)", "Chunks", "Chunk (s)"]
_R2 = ["", "misses", "B/F/Q", "", "", "back", "tier", "", "p99/max", "p99/max", "", "med./max"]
def _head(c1, c2):
    assert len(c1) == len(c2)
    return "\\begin{tabular}{@{}" + "l" * (len(c1) - 12) + "r" * 12 + "@{}}\\toprule\n" + " & ".join(c1) + "\\\\\n" + " & ".join(c2) + "\\\\\\midrule\n"
_esc = lambda x: x.replace("_", "\\_")
for part, grp in (("a", ("L1", "L2", "L3")), ("b", ("L4", "hardonly_L1", "hardonly_L2", "hardonly_L3", "hardonly_L4", "tightinj"))):  # two parts to stay legible
    t = _head(["Run", "Design", "$T_I$", "$D_B$", "Co-", "Jobs"] + _R1, ["", "", "(s)", "(s)", "runner", ""] + _R2)
    for r in (r for r in B3 if r["group"] in grp):
        t += _runrow(r, f"{_esc(r['run'])} & {_PN[r['policy']]} & {float(r['T_I']):g} & {float(r['brake_deadline']):.2f} & {'yes' if r['injection'] == '1' else 'no'}")
    w(f"tab_live3_runs_{part}.tex", t + "\\bottomrule\\end{tabular}\n")
assert {r["group"] for r in B3} == {"L1", "L2", "L3", "L4", "hardonly_L1", "hardonly_L2", "hardonly_L3", "hardonly_L4", "tightinj"}
t = _head(["$k$", "Run", "$T_I$", "$D_B$", "$D_F$", "Jobs"] + _R1, ["", "", "(s)", "(s)", "(s)", ""] + _R2)
for r in rd(f"live3_C-{_mid}_runs.csv"):
    t += _runrow(r, f"{r['k']} & {_esc(r['run'])} & {float(r['T_I']):g} & {float(r['brake_deadline']):.2f} & {float(r['fast_deadline']):g}")
w("tab_live3_chunk_runs.tex", t + "\\bottomrule\\end{tabular}\n")
assert len(B3) == 50 and sum(1 for _ in rd(f"live3_C-{_mid}_runs.csv")) == 6  # every planned run appears in the supplement

# Main Overleaf revision: compact live/tight simulation tables.
def compact_sim(rows, scenarios, filename, misskey, tight=False):
    by = {(r["scenario"], r["policy"]): r for r in rows}
    heads = {"iid": "i.i.d.", "burst": "Burst", "overload": "Overload",
             "tenant": r"\begin{tabular}[b]{@{}c@{}}Scarce\\slack\end{tabular}",
             "stress": r"\begin{tabular}[b]{@{}c@{}}Overrun\\stress\end{tabular}",
             "inject": r"\begin{tabular}[b]{@{}c@{}}LLM\\co-runner\end{tabular}"}
    t = r"\begin{tabular}{@{}l" + "r"*len(scenarios) + r"@{}}\toprule" + "\nPolicy & "
    t += " & ".join(heads[x] for x in scenarios) + r"\\\midrule" + "\n"
    for p in ["fifo1", "edf_inline", "mean_budget", "fast_only", "hfb", "dia", "hfb_safe"]:
        lab = {"fifo1": "FIFO (no isol.)", "hfb_safe": r"\textbf{\DIA{} (default)}"}.get(p, NM[p])
        if tight and p == "dia": lab += r"$^\dagger$"
        t += lab + "".join(f" & {pct(by[(x,p)]['useful'])} ({by[(x,p)][misskey]})" for x in scenarios) + "\\\\\n"
    w(filename, t + "\\bottomrule\\end{tabular}\n")
compact_sim(rd("sim_main.csv"), ["iid","burst","overload","tenant","stress","inject"], "tab_sim_live.tex", "hard_miss")
compact_sim(rd("tight_config.csv"), ["iid","burst","overload","stress"], "tab_sim_tight.tex", "misses", True)
mac("TightUtilG", f"{float(next(r for r in rd('tight_config.csv') if r['policy']=='dia')['bound_util']):.2f}")
with open(os.path.join(GEN, "macros.tex"), "w") as f:
    f.write("% AUTO-GENERATED by artifact/src/render.py from artifact/results -- do not edit by hand.\n")
    for k in sorted(M):
        f.write(f"\\newcommand{{\\{k}}}{{{M[k]}}}\n")
print("wrote", len(M), "macros")
