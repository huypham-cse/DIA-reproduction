"""Figures 4-6 (RQ3, overruns), one file per panel (JSA: no graphs combined in one file).
Figure 4: (a) brake responses of one live pair with a 14B co-runner, (b) what the accelerator ran when the co-runner
started (Gantt chart of the same pair). Figure 5: (a) misses in every live pair, (b) exceedance curves of the brake
response over every Session 3 run. Figure 6: simulated severity sweep.
Every value is read from the raw live traces and the artifact's result files."""
import csv, glob, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from figstyle import POLICY, SEG, TEXT, COLUMN, LABEL, along, check_labels, save, use_style  # noqa: E402

RES = os.path.join(HERE, "..", "..", "artifact", "results")
BDIR = glob.glob(os.path.join(RES, "traces", "live3", "B-*"))
assert len(BDIR) == 1
BDIR = BDIR[0]
SHOW_PAIR = 1  # pair shown in Figure 4; Figure 5a shows all pairs
GANTT = (39.0, 47.0)  # window of Figure 4b: the onset of the co-runner in that pair, short enough to read every segment
NAME = {"hfb_safe": "DIA", "hfb": "Hard-first BG"}
COL = {p: POLICY[n] for p, n in NAME.items()}
CORUNNER = "#F0F0F0"  # shading of the co-runner window in (a) and (b)


def runs(group, policy):
    """Trace files of one design in one group (exact policy name: 'hfb' must not match 'hfb_safe')."""
    pat = re.compile(rf"run_{group}_{policy}_(\d+)\.jsonl$")
    found = sorted((int(m.group(1)), p) for p in glob.glob(os.path.join(BDIR, f"run_{group}_*.jsonl"))
                   if (m := pat.search(os.path.basename(p))))
    return [p for _, p in found]


def events(path):
    return [json.loads(l) for l in open(path)]


def load(policy, rep):
    ev = events(runs("tightinj", policy)[rep])
    meta = next(e for e in ev if e["e"] == "meta")
    brake = sorted((e for e in ev if e["e"] == "seg" and e["kind"] == "brake"), key=lambda e: e["rel"])
    trig = sorted(e["t"] for e in ev if e["e"] == "overrun_trigger")
    win = next(e for e in ev if e["e"] == "corunner")["window"]
    return meta["cfg"], brake, trig, win, ev


def holds(trig, hold):
    """Safe-mode intervals: each overrun starts or extends a hold of `hold` seconds."""
    out = []
    for t in trig:
        if out and t <= out[-1][1]:
            out[-1][1] = t + hold
        else:
            out.append([t, t + hold])
    return out


npairs = len(runs("tightinj", "hfb"))
assert npairs == len(runs("tightinj", "hfb_safe")) == 3
misses = {p: [sum(1 for e in load(p, r)[1] if e.get("miss")) for r in range(npairs)] for p in ("hfb", "hfb_safe")}
rows = list(csv.DictReader(open(glob.glob(os.path.join(RES, "live3_B-*_runs.csv"))[0])))
nominal = [r for r in rows if r["group"] in ("L1", "L2", "L3", "L4")]
nom_miss, nom_runs = sum(int(r["misses"]) for r in nominal), len(nominal)
inj = {p: [r for r in rows if r["group"] == "tightinj" and r["policy"] == p] for p in ("hfb", "hfb_safe")}
assert [sum(int(r["misses"]) for r in inj[p]) for p in ("hfb", "hfb_safe")] == [sum(misses["hfb"]), sum(misses["hfb_safe"])]
sweep = list(csv.DictReader(open(os.path.join(RES, "stress_sweep.csv"))))

use_style()
# ---- Figure 4a: one pair over time, full text width
cfg, _, _, win, _ = load("hfb", SHOW_PAIR)
DB = cfg["brake_deadline"]
fig, a = plt.subplots(figsize=(TEXT, 1.6), layout="constrained")
a.axvspan(*win, color=CORUNNER, zorder=0, lw=0)
a.axvspan(*GANTT, ymin=0.0, ymax=1.0, facecolor="none", edgecolor="#8A8A8A", lw=0.6, ls=(0, (2, 2)), zorder=1)  # window of (b)
a.text(win[1] - 0.5, 1.46, "14B co-runner active", ha="right", va="top", fontsize=LABEL, color="#555555")
data = []  # every plotted response, which no label may cover
for p in ("hfb", "hfb_safe"):
    cfg_p, brake, trig, _, _ = load(p, SHOW_PAIR)
    t = [e["rel"] for e in brake]; r = [e["end"] - e["rel"] for e in brake]
    data += along(t, r, 4)
    nm_ = sum(1 for e in brake if e.get("miss"))
    a.plot(t, r, "-", color=COL[p], lw=0.7, alpha=0.95, label=f"{NAME[p]} ({nm_} miss{'' if nm_ == 1 else 'es'})")
    mt = [e["rel"] for e in brake if e.get("miss")]; mr = [e["end"] - e["rel"] for e in brake if e.get("miss")]
    a.plot(mt, mr, "x", color=COL[p], ms=4, mew=1.1)
    if p == "hfb_safe":
        for i, (s, e) in enumerate(holds(trig, cfg_p["safe_hold"])):
            a.plot([s, min(e, cfg_p["horizon_s"])], [0.03, 0.03], "-", color=COL[p], lw=3.0, solid_capstyle="butt",
                   label="DIA in safe mode" if i == 0 else None)
a.axhline(DB, color="black", ls="--", lw=0.7)
a.text(1.0, DB + 0.02, f"brake deadline $D_B={DB:g}$ s", fontsize=LABEL, va="bottom")
a.set_xlim(0, cfg["horizon_s"]); a.set_ylim(0, 1.5)
a.set_xlabel("Release time of the brake job (s)"); a.set_ylabel("Brake response (s)")
a.legend(loc="lower right", fontsize=LABEL, ncol=3, bbox_to_anchor=(1.0, 1.0), borderaxespad=0.1)
check_labels(a, data)
save(fig, os.path.join(HERE, "fig_overrun_a"))

# ---- Figure 4b: what the accelerator ran around the onset of the co-runner (same pair), drawn like the schedules of
# Figure 1: one strip per design, segments in the class colours with white gaps, crosses for missed brake deadlines
fig, g = plt.subplots(figsize=(TEXT, 1.75), layout="constrained")
LANES = (("hfb", 1.0), ("hfb_safe", 0.0))
H = 0.5  # strip height; the strips are one unit apart
g.axvspan(win[0], GANTT[1], color=CORUNNER, zorder=0, lw=0)
marks = []  # miss crosses, which no label may cover
for p, y in LANES:
    cfg_p, _, trig, _, ev = load(p, SHOW_PAIR)
    segs = [e for e in ev if e["e"] == "seg" and e["end"] > GANTT[0] and e["start"] < GANTT[1]]
    # what Section 7.3 says about this window: both designs overrun once the co-runner starts; Hard-first BG keeps
    # serving chunks and misses again; DIA runs no chunk while in safe mode, which starts at its first overrun
    late = [e for e in segs if e["start"] >= win[0]]
    assert any(e.get("over") for e in late), p
    if p == "hfb":
        assert sum(1 for e in late if e["kind"] == "brake" and e.get("miss")) >= 2
        assert any(e["kind"] == "chunk" for e in late if e["start"] > min(x["end"] for x in late if x.get("over")))
    else:
        hs = holds(trig, cfg_p["safe_hold"])
        assert hs and not any(e["kind"] == "chunk" and s <= e["start"] < t for e in ev if e["e"] == "seg" for s, t in hs)
    for e in segs:
        over = bool(e.get("over"))
        g.broken_barh([(e["start"], e["end"] - e["start"])], (y - H / 2, H), facecolors=SEG[e["kind"]],
                      edgecolors="black" if over else "white", linewidth=0.8 if over else 0.5,
                      hatch="////" if over else None, zorder=3 if over else 2)
        if e["kind"] == "brake" and e.get("miss"):
            g.plot(e["end"], y + H / 2 + 0.15, "x", color="black", ms=4.5, mew=1.2, zorder=4)
            marks.append((e["end"], y + H / 2 + 0.15))
    if p == "hfb_safe":  # safe mode as in (a): a bar under the strip
        for s, t in holds(trig, cfg_p["safe_hold"]):
            if s < GANTT[1]:
                yb = y - H / 2 - 0.13
                g.plot([s, min(t, GANTT[1])], [yb, yb], "-", color=COL[p], lw=3.0, solid_capstyle="butt", zorder=2)
                g.text(s, yb - 0.1, "DIA in safe mode: no escalation", fontsize=LABEL, color=COL[p], ha="left", va="top")
g.text(GANTT[1] - 0.05, 1.0 + H / 2 + 0.33, "14B co-runner active", fontsize=LABEL, color="#555555", ha="right", va="top")
g.set_yticks([y for _, y in LANES]); g.set_yticklabels(["Hard-first BG\n(no safe mode)", "DIA\n(with safe mode)"])
g.tick_params(axis="y", length=0)
g.set_ylim(-0.95, 1.62); g.set_xlim(*GANTT); g.set_xticks(range(int(GANTT[0]), int(GANTT[1]) + 1))
g.grid(False); g.spines["left"].set_visible(False)
g.set_xlabel("Time in the run (s)")
handles = [Patch(facecolor=SEG["brake"], label="brake job (hard)"), Patch(facecolor=SEG["fast"], label="fast tier (hard)"),
           Patch(facecolor=SEG["chunk"], label="14B chunk (optional)"),
           Patch(facecolor="white", edgecolor="black", hatch="////", linewidth=0.8, label="above its measured bound"),
           Line2D([], [], ls="none", marker="x", color="black", ms=4.5, mew=1.2, label="brake deadline missed")]
g.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=5, fontsize=LABEL, handlelength=1.2,
         columnspacing=1.2, borderaxespad=0.1)
check_labels(g, marks)
save(fig, os.path.join(HERE, "fig_overrun_b"))

# ---- Figure 5a: every live pair (paired by input stream)
fig, b = plt.subplots(figsize=(COLUMN, 1.5), layout="constrained")
for i in range(npairs):
    y = npairs - 1 - i
    xh, xd = misses["hfb"][i], misses["hfb_safe"][i]
    b.plot([xd, xh], [y, y], "-", color="#BBBBBB", lw=2.2, solid_capstyle="round", zorder=1)
    b.plot(xh, y, "o", color=COL["hfb"], ms=5.5, zorder=2, label=NAME["hfb"] if i == 0 else None)
    b.plot(xd, y, "o", color=COL["hfb_safe"], ms=5.5, zorder=2, label=NAME["hfb_safe"] if i == 0 else None)
    b.text(xh + 0.7, y, str(xh), va="center", ha="left", fontsize=LABEL, color=COL["hfb"])
    b.text(xd - 0.7, y, str(xd), va="center", ha="right", fontsize=LABEL, color=COL["hfb_safe"])
b.set_yticks(range(npairs)); b.set_yticklabels([f"pair {npairs - y}" for y in range(npairs)])
b.tick_params(axis="y", length=0)
b.set_xticks([0, 5, 10, 15]); b.set_xlim(-2.2, 18.5); b.set_ylim(-0.55, npairs - 0.45)
b.grid(axis="x", visible=True); b.grid(axis="y", visible=False); b.spines["left"].set_visible(False)
b.set_xlabel("Brake misses per run")
b.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), fontsize=LABEL, ncol=2, handlelength=0.8, borderaxespad=0.1)
save(fig, os.path.join(HERE, "fig_live_pairs"))

# ---- Figure 5b: exceedance curves of the normalised brake response over every Session 3 run
def responses(group, policy):
    out = []
    for path in runs(group, policy):
        out += [(e["end"] - e["rel"]) / (e["dl"] - e["rel"]) for e in events(path) if e["e"] == "seg" and e["kind"] == "brake"]
    return sorted(out)


fig, c = plt.subplots(figsize=(COLUMN, 2.3), layout="constrained")
CURVES, FRAC = [], {}
for p in ("hfb", "hfb_safe"):
    CURVES.append((p, "nominal", sum((responses(L, p) for L in ("L1", "L2", "L3", "L4")), [])))
    CURVES.append((p, "co-runner", responses("tightinj", p)))
for p, kind, xs in CURVES:
    xs = sorted(xs); n = len(xs)
    ys = [1 - i / n for i in range(n)]  # P(R/D >= x) at each sample, step plot
    c.step(xs, ys, where="post", color=COL[p], lw=1.3 if kind == "co-runner" else 0.9,
           ls="-" if kind == "co-runner" else (0, (3, 1.5)), label=f"{NAME[p]}, {kind}")
    if kind == "co-runner":
        frac = FRAC[p] = sum(x > 1 for x in xs) / n
        c.plot(1.0, frac, "o", color=COL[p], ms=3.5, zorder=4)
        c.annotate(f"{100 * frac:.1f}% missed", (1.0, frac), xytext=(-4, -3) if p == "hfb" else (4, -3), textcoords="offset points",
                   fontsize=LABEL, color=COL[p], ha="right" if p == "hfb" else "left", va="top")
    else:
        assert max(xs) < 0.8  # Section 7.3: nominal brake responses stayed well below the deadline
assert FRAC["hfb_safe"] < 0.5 * FRAC["hfb"]  # Section 7.3: safe mode removed most of the tail beyond the deadline
c.axvline(1.0, color="black", ls="--", lw=0.7)
c.text(0.98, 1.0e-3 * 1.25, "deadline", fontsize=LABEL, rotation=90, ha="right", va="bottom")
c.set_yscale("log"); c.set_ylim(1e-3, 1.4); c.set_xlim(0, 1.9)
c.set_xlabel("Brake response / brake deadline")
c.set_ylabel("Exceedance fraction")
c.grid(axis="x", visible=True)
c.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2, fontsize=LABEL, handlelength=2.0, borderaxespad=0.1)
save(fig, os.path.join(HERE, "fig_live_tail"))

# ---- Figure 6: simulated severity sweep
fig, d = plt.subplots(figsize=(COLUMN, 2.1), layout="constrained")
SW = [("fifo1", "FIFO", "D"), ("edf_inline", "AccIDK-EDF", "s"), ("mean_budget", "Mean-budget", "^"),
      ("hfb", "Hard-first BG", "o"), ("hfb_safe", "DIA", "o")]
for key, nm, mk in SW:
    pts = sorted((float(r["factor"]), float(r["misses"])) for r in sweep if r["policy"] == key)
    d.plot([x for x, _ in pts], [y for _, y in pts], "-" + mk, color=POLICY[nm], ms=3.2, lw=1.6 if key == "hfb_safe" else 1.0, label=nm, zorder=3 if key == "hfb_safe" else 2)
d.set_yscale("symlog", linthresh=1); d.set_ylim(0, 400)
d.set_xlabel("Slowdown of every segment (×)"); d.set_ylabel("Hard misses per run")
d.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), fontsize=LABEL, ncol=3, handlelength=1.6, columnspacing=0.9, borderaxespad=0.1)
save(fig, os.path.join(HERE, "fig_severity"))
print("pairs", misses, "nominal", nom_miss, "of", nom_runs, "runs")
