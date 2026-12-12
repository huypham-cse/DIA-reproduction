"""Figure 7: what the promise lane costs under scarce slack (one panel).
Hollow markers: every admissible server configuration (Q, P) of DIA+G in the Q/P sweep (5 seeds each).
Filled markers with 95% bootstrap CIs: DIA, the best admissible DIA+G and DIA+GR (10 seeds each).
The markers are explained in a legend above the plot, as in Figures 4-6; only short labels sit next to the data.
Every value is read from the artifact's result files."""
import csv, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from figstyle import POLICY, COLUMN, LABEL, along, check_labels, save, use_style  # noqa: E402

RES = os.path.join(HERE, "..", "..", "artifact", "results")
S = json.load(open(os.path.join(RES, "summary.json")))
C, QB = S["config"], S["qp_best"]
JOBS = C["horizon_s"] / C["tenant_T"]  # tenant jobs per run; the sweep stores the mean miss count per run
rows = [r for r in csv.DictReader(open(os.path.join(RES, "qp_sweep.csv"))) if r["scenario"] == "tenant" and r["T1_ok"] == "1"]
quiet = [r for r in rows if float(r["guar_share"]) == 0]  # lanes that never made a promise
loud = sorted((r for r in rows if float(r["guar_share"]) > 0), key=lambda r: float(r["useful"]))
assert rows and quiet and len(loud) == 2 and len({(r["useful"], r["tenant_miss"]) for r in quiet}) == 1
def sx(r): return 100 * float(r["tenant_miss"]) / JOBS
def sy(r): return 100 * float(r["useful"])
def cfg(r): return f"$m{{=}}{r['m']}$, $U_s{{=}}{float(r['Us']):g}$"
P = {k: QB["policies"][k] for k in ("hfb_safe", "dia", "dia_r")}
assert int(QB["m"]) == int(loud[-1]["m"]) and float(QB["Us"]) == float(loud[-1]["Us"])  # the best lane is the upper one

use_style()
fig, ax = plt.subplots(figsize=(COLUMN, 2.5), layout="constrained")
LANE = dict(ls="none", marker="o", ms=7, mfc="none", mec=POLICY["DIA+G"], mew=0.7)
ax.plot([sx(r) for r in rows], [sy(r) for r in rows], zorder=2, **LANE)
FILLED = (("hfb_safe", "DIA", "o"), ("dia", "DIA+G", "s"), ("dia_r", "DIA+GR", "D"))
for key, nm, mk in FILLED:
    p = P[key]
    x, y = 100 * p["tenant_miss_rate"], 100 * p["useful"]
    ax.errorbar(x, y, xerr=[[x - 100 * p["t_lo"]], [100 * p["t_hi"] - x]], yerr=[[y - 100 * p["lo"]], [100 * p["hi"] - y]],
                fmt=mk, color=POLICY[nm], ms=4.5, elinewidth=0.8, capsize=0, zorder=3)

d, g = P["hfb_safe"], P["dia"]
xd, yd = 100 * d["tenant_miss_rate"], 100 * d["useful"]
xg, yg = 100 * g["tenant_miss_rate"], 100 * g["useful"]
# short labels next to the data; the legend says what each marker is
ax.text(100 * d["t_lo"] - 1.8, yd, f"{len(quiet)} of {len(rows)} lanes:\nno promise", color=POLICY["DIA+G"], fontsize=LABEL,
        ha="right", va="center")
ax.text(xg, 100 * g["hi"] + 0.4, cfg(loud[-1]), color=POLICY["DIA+G"], fontsize=LABEL, ha="center", va="bottom")
ax.text(sx(loud[0]) + 1.8, sy(loud[0]), cfg(loud[0]), color=POLICY["DIA+G"], fontsize=LABEL, ha="left", va="center")
a0, a1 = (xd + 1.0, yd + 0.15), (xg - 1.0, yg - 0.1)
ax.annotate("", xy=a1, xytext=a0, arrowprops=dict(arrowstyle="->", color="#555555", lw=0.6, shrinkA=2, shrinkB=2))
ax.text((xd + xg) / 2 - 1.0, (yd + yg) / 2 + 0.85,
        f"+{yg - yd:.1f} pts useful,\n$\\times${g['tenant_miss_rate'] / d['tenant_miss_rate']:.1f} tenant misses",
        color="#555555", fontsize=LABEL, ha="right", va="bottom")
ax.set_xlim(0, 60)
ax.set_ylim(71, 85)
ax.set_xlabel("Tenant jobs that missed their deadline (%)")
ax.set_ylabel("Useful-correct decisions (%)")
handles = [Line2D([], [], ls="none", marker="o", color=POLICY["DIA"], ms=4.5, label="DIA"),
           Line2D([], [], label="DIA+G, one admissible lane", **LANE),
           Line2D([], [], ls="none", marker="s", color=POLICY["DIA+G"], ms=4.5, label="DIA+G, best admissible lane"),
           Line2D([], [], ls="none", marker="D", color=POLICY["DIA+GR"], ms=4.5, label="DIA+GR")]
ax.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2, fontsize=LABEL, handlelength=1.0,
          columnspacing=1.2, borderaxespad=0.1)
# no label may overlap another, come near a marker (the hollow ones have a 3.5 pt radius) or touch the arrow
pts = [(sx(r), sy(r)) for r in rows] + [(100 * P[k]["tenant_miss_rate"], 100 * P[k]["useful"]) for k, _, _ in FILLED]
check_labels(ax, pts + along([a0[0], a1[0]], [a0[1], a1[1]], 30), pad_pt=5)
print(save(fig, os.path.join(HERE, "fig_promise")))
