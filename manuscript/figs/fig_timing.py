"""Figure 3: measured bounds and certifiable timing, one file per panel (JSA: no graphs combined in one file).
Every value is read from the artifact's result files."""
import csv, glob, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import matplotlib.pyplot as plt  # noqa: E402
from figstyle import PALETTE, POLICY, BASELINE, LABEL, TEXT, along, check_labels, save, use_style  # noqa: E402

RES = os.path.join(HERE, "..", "..", "artifact", "results")
GEN = os.path.join(HERE, "..", "generated")
W, H = 0.32 * TEXT, 2.0  # each panel is set at 0.32\textwidth

# (a) bounds: parse the generated in-situ table (itself rendered from summary.json and the isolated traces)
rows = {}
for line in open(os.path.join(GEN, "tab_insitu.tex")):
    cells = [c.strip() for c in line.split("&")]
    if len(cells) == 5 and cells[0][:5] in ("Brake", "Fast ", "14B c"):
        rows[cells[0][:5]] = [None if c in ("--", "--\\\\") else float(c.rstrip("\\")) for c in cells[1:]]
b3 = glob.glob(os.path.join(RES, "traces", "live3", "B-*"))
assert len(b3) == 1
sz2 = json.load(open(os.path.join(b3[0], "sizing.json")))
kinds = [("Brake", "Brake\n(0.5B)", sz2["C_brake"]), ("Fast ", "Fast tier\n(3B)", sz2["C_fast"]), ("14B c", "14B chunk\n($k=8$)", sz2["qbar"])]

# (b) certifiable region: shortest D_B passing Theorem 1, by job period
reg = list(csv.DictReader(open(os.path.join(RES, "timing_region.csv"))))
TI = [float(r["T_I"]) for r in reg]
def col(name):
    return [float(r[name]) if r[name] else None for r in reg]
# (b, c) second machine, chunk-size sweep
c3 = sorted(csv.DictReader(open(glob.glob(os.path.join(RES, "live3_C-*_summary.csv"))[0])), key=lambda r: int(r["k"]))
k8 = next(r for r in c3 if r["k"] == "8")
ti2k = sorted((k for k in k8 if k.startswith("DBmin_TI")), key=lambda k: float(k[len("DBmin_TI"):]))
ti2 = [float(k[len("DBmin_TI"):]) for k in ti2k]
# the chunk size every other experiment uses
K = re.search(r"\\newcommand\{\\ChunkK\}\{(\d+)\}", open(os.path.join(GEN, "macros.tex")).read()).group(1)
assert K in [r["k"] for r in c3]

use_style()
# ---- (a) execution bounds
fig, ax = plt.subplots(figsize=(W, H), layout="constrained")
w = 0.26
iso = [rows[k][3] for k, _, _ in kinds]; ins = [rows[k][2] for k, _, _ in kinds]; m2 = [v for _, _, v in kinds]
for i, (v_iso, v_in, v_m2) in enumerate(zip(iso, ins, m2)):
    if v_iso is not None:
        ax.bar(i - w, v_iso, w, color=BASELINE, label="isolated" if i == 1 else None)
    ax.bar(i, v_in, w, color=PALETTE["blue"], label="in situ" if i == 0 else None)
    ax.bar(i + w, v_m2, w, color=PALETTE["cyan"], label="in situ, 2nd machine" if i == 0 else None)
    if v_iso is not None:
        ax.annotate(f"×{v_in / v_iso:.1f}", (i, v_in), xytext=(0, 1.5), textcoords="offset points", ha="center", va="bottom", fontsize=LABEL)
ax.set_xticks(range(len(kinds))); ax.set_xticklabels([n for _, n, _ in kinds])
ax.set_ylabel("Execution bound (s)"); ax.set_ylim(0, 1.12)
ax.legend(loc="upper left", fontsize=LABEL, handlelength=1.0)
save(fig, os.path.join(HERE, "fig_timing_a"))
# ---- (b) certifiable region: DIA blue, its second machine cyan, the promise lane (DIA+G) red as in Figure 7
fig, ax = plt.subplots(figsize=(W, H), layout="constrained")
none, m1, m2l = col("none"), col("m1_u50"), col("m2_u50")
SER = [([t for t, v in zip(TI, none) if v], [v for v in none if v], "-o", POLICY["DIA"], {}),
       ([t for t, v in zip(TI, m1) if v], [v for v in m1 if v], "-s", POLICY["DIA+G"], {}),
       ([t for t, v in zip(TI, m2l) if v], [v for v in m2l if v], "--^", POLICY["DIA+G"], {"mfc": "white"}),
       (ti2, [float(k8[k]) for k in ti2k], ":o", PALETTE["cyan"], {"mfc": "white"})]
pts = []
for xs, ys, fmt, colr, kw in SER:
    ax.plot(xs, ys, fmt, color=colr, ms=3.5, **kw)
    pts += along(xs, ys)
for vals, colr in ((m1, POLICY["DIA+G"]), (none, POLICY["DIA"])):  # x: no certifiable deadline at that period
    for t, v in zip(TI, vals):
        if v is None:
            ax.plot(t, 3.05, "x", color=colr, ms=4)
            pts.append((t, 3.05))
ax.set_xlabel("Job period $T_I$ (s)"); ax.set_ylabel("Shortest certifiable $D_B$ (s)")
ax.set_ylim(0, 3.3); ax.set_xlim(0.4, 2.35)
# direct labels instead of a legend over the data
ax.text(0.72, 1.42, "DIA", color=POLICY["DIA"], fontsize=LABEL, va="bottom")
ax.text(0.72, 0.77, "DIA, 2nd machine", color=PALETTE["cyan"], fontsize=LABEL, va="bottom")
ax.text(2.33, 2.78, "promise lane, $U_s{=}0.5$", color=POLICY["DIA+G"], fontsize=LABEL, va="bottom", ha="right")
ax.text(2.07, m1[-1] + 0.03, "$m{=}1$", color=POLICY["DIA+G"], fontsize=LABEL, va="bottom")  # above its end point
ax.text(2.07, m2l[-1] - 0.03, "$m{=}2$", color=POLICY["DIA+G"], fontsize=LABEL, va="top")  # below its end point
check_labels(ax, pts)
save(fig, os.path.join(HERE, "fig_timing_b"))
# ---- (c) live chunk-size sweep on the second machine (cyan and hollow, as its series in (b)); labels clear of the line
fig, ax = plt.subplots(figsize=(W, H), layout="constrained")
ex = [float(r["esc_time_med"]) for r in c3]; dy = [float(r["DBmin_TI0.75"]) for r in c3]
ax.plot(ex, dy, ":o", color=PALETTE["cyan"], mfc="white", ms=4.5)
for r, xv, yv in zip(c3, ex, dy):
    pct = 100 * (float(r["esc_time_vs_kmax"]) - 1)
    offset, ha, va = {"4": ((0, -6), "center", "top"), "8": ((7, 10), "left", "bottom"), "16": ((0, 6), "left", "bottom")}[r["k"]]
    ax.annotate(f"$k={r['k']}$" + (" (default)" if r["k"] == K else "") + (f"\n+{pct:.0f}% time" if pct > 0.5 else ""),
                (xv, yv), xytext=offset, textcoords="offset points", fontsize=LABEL, ha=ha, va=va)
ax.set_xlabel("Median escalation time (s)"); ax.set_ylabel("Shortest certifiable $D_B$ (s)")
ax.set_xlim(0.8, 1.45); ax.set_ylim(0.3, 1.0)
check_labels(ax, along(ex, dy))
save(fig, os.path.join(HERE, "fig_timing_c"))
