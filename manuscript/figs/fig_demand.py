"""The hard-path test of Theorem 1 at the tight configuration (one panel).
Demand B(L) + sum_i dbf_i(L) of the hard set H (brake task and fast tier) for DIA, and the same plus the server's dbf
for DIA+G, against the supply L. The step functions are evaluated densely; the markers are the check points of the test.
Inputs are the in-situ bounds and server of summary.json ("config", "tight"), exactly as experiments.py builds the tight
configuration, and the test is the artifact's own code (analysis.py). Every value is read or recomputed from the artifact."""
import csv, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "artifact", "src"))
import numpy as np  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
import analysis  # noqa: E402
from figstyle import BASELINE, COLUMN, LABEL, POLICY, SEG, along, check_labels, save, use_style  # noqa: E402

RES = os.path.join(HERE, "..", "..", "artifact", "results")
S = json.load(open(os.path.join(RES, "summary.json")))
C, TG = S["config"], S["tight"]
qbar, Q, P = C["qbar"], C["Q"], C["P"]
H = [(C["C_brake"], TG["D_B"], TG["D_B"]), (C["C_fast"], TG["T_I"], TG["D_F"])]  # as in experiments.py (tight configuration)
SRV = (Q, P, P)

# ---- validation against the artifact's test and its stored results
U_H = sum(c / t for c, t, _ in H)
U_G = U_H + Q / P
for r in csv.DictReader(open(os.path.join(RES, "tight_config.csv"))):  # dia = DIA+G, every other policy runs H alone
    assert abs(float(r["bound_util"]) - (U_G if r["policy"] == "dia" else U_H)) < 1e-6, r
ok, slack, rows = analysis.hard_test_noserver(H, qbar)
assert ok and TG["T1_noserver"] and not TG["T1_server"]
assert not analysis.hard_test(H, Q, P, qbar)[0]  # U_G >= 1: Theorem 1 cannot certify DIA+G here
assert all(c < qbar for c, _, _ in H)  # so B(L) = qbar for every L: one escalation chunk


def B(L): return max([qbar] + [c for c, _, d in H if d > L])
def lhs_h(L): return B(L) + sum(analysis.dbf(c, t, d, L) for c, t, d in H)
def lhs_g(L): return lhs_h(L) + analysis.dbf(*SRV, L)


assert all(abs(lhs_h(L) - v) < 1e-12 for L, v in rows)
L_min, v_min = min(rows, key=lambda r: r[0] - r[1])
assert abs((L_min - v_min) - slack) < 1e-12

X = 6.25  # about 4.8 brake periods; the check set runs on to L* (printed below) with growing slack
pts = [L for L, _ in rows if L <= X]
steps = sorted({d + k * t for c, t, d in H + [SRV] for k in range(int(X / t) + 2) if d + k * t <= X + 1e-9})
L0 = min(rows)[0]  # first check point: no deadline fits in a shorter window
grid = np.array(sorted(set(np.linspace(L0, X, 2500)) | set(steps) | {s - 1e-9 for s in steps if s > L0}))
yh = np.array([lhs_h(L) for L in grid])
yg = np.array([lhs_g(L) for L in grid])
assert np.all(yh <= grid + 1e-12), "DIA demand above supply"
cross = grid[np.argmax(yg > grid + 1e-12)]
assert abs(cross - P) < 1e-12 and lhs_g(P) > P  # DIA+G first exceeds the supply at the server's first deadline
Lstar = rows[-1][0]
print(f"tasks H={H}, qbar={qbar}, server Q={Q}, P={P}")
print(f"U_H={U_H:.6f}  U_G={U_G:.6f}  check points={len(rows)} up to {Lstar:.2f} s")
print(f"min slack {1000 * slack:.1f} ms at L={L_min:.2f} s (lhs {v_min:.3f} s); DIA+G lhs {lhs_g(P):.3f} s > L={P:.2f} s")

# ---- figure
use_style()
fig, ax = plt.subplots(figsize=(COLUMN, 2.45), layout="constrained")
ax.fill_between([L0, X], 0, qbar, color=SEG["chunk"], alpha=0.22, lw=0, zorder=1)
ax.plot([0, X], [0, X], color=BASELINE, lw=1.0, zorder=2)
ax.plot(grid, yg, color=POLICY["DIA+G"], lw=1.0, zorder=3)
ax.plot(grid, yh, color=POLICY["DIA"], lw=1.2, zorder=4)
ax.plot(pts, [lhs_h(L) for L in pts], ls="none", marker="o", ms=2.8, color=POLICY["DIA"], zorder=5)
ax.plot([P], [lhs_g(P)], ls="none", marker="x", ms=4, mew=1.0, color=POLICY["DIA+G"], zorder=5)

ax.text((L0 + X) / 2, qbar / 2, r"$B(L)=\bar q$: one escalation chunk", fontsize=LABEL, ha="center", va="center",
        color="#7A5200")
# texts and arrows apart, so that check_labels measures the text boxes alone
ARROW = dict(arrowstyle="->", color="#555555", lw=0.6, shrinkA=0, shrinkB=2)
t_s, a_s = (0.15, 2.75), (L_min, v_min)
ax.text(*t_s, f"smallest slack,\n{1000 * slack:.0f} ms at $L=D_B$", fontsize=LABEL, ha="left", va="bottom", color=POLICY["DIA"])
ax.annotate("", xy=a_s, xytext=(0.75, 2.65), arrowprops=ARROW)
t_g, a_g = (P, 4.75), (P, lhs_g(P))
ax.text(*t_g, "DIA+G exceeds\nthe supply at $L=P$", fontsize=LABEL, ha="center", va="bottom", color=POLICY["DIA+G"])
ax.annotate("", xy=a_g, xytext=(P, 4.65), arrowprops=ARROW)
ax.set_xlim(0, X)
ax.set_ylim(0, 1.05 * yg.max())
ax.set_xlabel("Interval length $L$ (s)")
ax.set_ylabel("Demand and supply (s)")
handles = [Line2D([], [], color=BASELINE, lw=1.0, label="supply $L$"),
           Patch(color=SEG["chunk"], alpha=0.22, lw=0, label=r"blocking $B(L)$"),
           Line2D([], [], color=POLICY["DIA"], lw=1.2, marker="o", ms=2.8, label=f"DIA, check points ($U={U_H:.2f}$)"),
           Line2D([], [], color=POLICY["DIA+G"], lw=1.0, label=f"DIA+G, with server ($U={U_G:.2f}$)")]
ax.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2, fontsize=LABEL, handlelength=1.4,
          columnspacing=1.0, borderaxespad=0.1)
sub = slice(None, None, 25)  # sampled curves for the overlap check (the steps are dense)
data = (list(zip(grid[sub], yh[sub])) + list(zip(grid[sub], yg[sub])) + along([0, X], [0, X], 40) + [(L, lhs_h(L)) for L in pts]
        + [(P, lhs_g(P))])
check_labels(ax, data)
print(save(fig, os.path.join(HERE, "fig_demand")))
