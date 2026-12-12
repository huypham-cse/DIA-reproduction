"""Figure: hard misses against useful-correct decisions at the tight configuration (the data of Table 5b).
One facet per scenario. The x axis is broken: policies without a miss sit in the band "0" (spread horizontally only
so that coinciding markers stay visible), the others on a logarithmic axis of hard misses summed over all seeds.
Markers are means over seeds with 95% CIs (mostly hidden by the markers). Every value is read from
artifact/results/tight_config.csv, the file that render.py turns into Table 5b."""
import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from figstyle import BASELINE, LABEL, POLICY, TEXT, save, use_style  # noqa: E402

RES = os.path.join(HERE, "..", "..", "artifact", "results")
ROWS = {(r["scenario"], r["policy"]): r for r in csv.DictReader(open(os.path.join(RES, "tight_config.csv")))}
SCEN = [("iid", "i.i.d."), ("burst", "Burst"), ("overload", "Overload"), ("stress", "Overrun stress")]
# key in the CSV, name (as in Table 5 and figstyle.POLICY), marker, x position inside the band "0"
POL = [("fifo1", "FIFO", "D", None), ("edf_inline", "AccIDK-EDF", "s", None), ("mean_budget", "Mean-budget", "^", None),
       ("fast_only", "Fast-only", "v", 0.5), ("hfb", "Hard-first BG", "o", 0.2), ("dia", "DIA+G", "s", 0.8),
       ("hfb_safe", "DIA", "o", 0.5)]
assert all((s, k) in ROWS for s, _ in SCEN for k, *_ in POL), "tight_config.csv lacks a cell of Table 5b"
# the claims of Section 7.1 that the figure shows: DIA has no miss under nominal inputs, every cascade misses
for s in ("iid", "burst", "overload"):
    assert int(ROWS[(s, "hfb_safe")]["misses"]) == 0
    assert all(int(ROWS[(s, k)]["misses"]) > 0 for k in ("fifo1", "edf_inline", "mean_budget"))
assert all(int(ROWS[("stress", k)]["misses"]) > 0 for k, *_ in POL)  # infeasible: even Fast-only misses


def style(name, mk):
    if name == "Fast-only":  # the floor without escalation: hollow, so it reads as a reference
        return dict(marker=mk, ms=4.6, mfc="white", mec=BASELINE, mew=0.9)
    if name in ("Hard-first BG", "DIA+G"):  # variants of DIA: hollow, so DIA stays visible where they coincide
        return dict(marker=mk, ms=6.0, mfc="none", mec=POLICY[name], mew=1.1)
    return dict(marker=mk, ms=5.2 if name == "DIA" else 4.4, mfc=POLICY[name], mec="white" if name == "DIA" else POLICY[name],
                mew=0.5)


use_style()
fig = plt.figure(figsize=(TEXT, 2.4), layout="constrained")
subs = fig.subfigures(1, len(SCEN), wspace=0.02)
half_ci = []  # (axes, 95% CI half-width in points of %, marker size): the caption says every interval hides behind its marker
for i, ((s, title), sf) in enumerate(zip(SCEN, subs)):
    a0, a1 = sf.subplots(1, 2, sharey=True, width_ratios=[0.8, 2.6], gridspec_kw={"wspace": 0.04})
    sf.suptitle(title, fontsize=8)
    for key, name, mk, x0 in POL:
        r = ROWS[(s, key)]
        y, lo, hi, m = 100 * float(r["useful"]), 100 * float(r["lo"]), 100 * float(r["hi"]), int(r["misses"])
        ax, x = (a0, x0) if m == 0 else (a1, m)
        ax.plot(x, y, ls="none", zorder=4 if name == "DIA" else 3, **style(name, mk))
        half_ci.append((ax, max(y - lo, hi - y), style(name, mk)["ms"]))
    a0.set_xlim(0, 1)
    a0.set_xticks([0.5], ["0"])
    a1.set_xscale("log")
    a1.set_xlim(60, 3.5e4)
    a1.set_xticks([1e2, 1e3, 1e4], ["$10^2$", "$10^3$", "$10^4$"])
    a1.minorticks_off()
    a0.set_ylim(-3, 100)
    a0.set_yticks(range(0, 101, 20))
    if i:
        a0.tick_params(labelleft=False)
    else:
        a0.set_ylabel("Useful-correct decisions (%)")
    a1.spines["left"].set_visible(False)
    a1.tick_params(left=False)
    # break marks where the band "0" ends and the logarithmic axis starts
    for ax, xs in ((a0, 1.0), (a1, 0.0)):
        ax.plot([xs - 0.04 * (1 if ax is a0 else 0.31), xs + 0.04 * (1 if ax is a0 else 0.31)], [-0.025, 0.025],
                transform=ax.transAxes, color="black", lw=0.6, clip_on=False)
fig.supxlabel("Hard misses (summed over all seeds; logarithmic beyond 0)", fontsize=8)
handles = [Line2D([], [], ls="none", label=name + ("$^\\dagger$" if key == "dia" else ""), **style(name, mk))
           for key, name, mk, _ in POL]
fig.legend(handles=handles, loc="outside upper center", ncol=len(POL), fontsize=LABEL, handlelength=1.0,
           columnspacing=1.3, borderaxespad=0.1)
fig.canvas.draw()
for ax, h, ms in half_ci:  # CI half-width on paper (pt) against the marker radius (pt)
    pt_per_unit = (ax.transData.transform((0, 1))[1] - ax.transData.transform((0, 0))[1]) * 72 / fig.dpi
    assert h * pt_per_unit < ms / 2, f"a 95% CI ({h:.2f} points) is larger than its marker"
print("largest CI half-width (points of %):", round(max(h for _, h, _ in half_ci), 2))
print(save(fig, os.path.join(HERE, "fig_tradeoff")))
