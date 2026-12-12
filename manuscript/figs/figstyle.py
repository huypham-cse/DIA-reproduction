"""Shared matplotlib style of the manuscript figures: Okabe-Ito colours, the text face of the paper (Charis SIL with
STIX mathematics, as in the Elsevier CAS template), built at the printed width of the double-column layout."""
import logging
import os
import subprocess

import matplotlib as mpl
import matplotlib.pyplot as plt
from matplotlib import font_manager

# printed widths in inches (Elsevier CAS double-column class: 173.8 mm text block, 18 pt column gap)
TEXT = 6.84
COLUMN = 3.30

# Okabe-Ito: distinguishable under common colour-vision deficiencies and in greyscale print.
PALETTE = {
    "blue": "#0072B2", "orange": "#E69F00", "green": "#009E73", "red": "#D55E00",
    "purple": "#CC79A7", "cyan": "#56B4E9", "yellow": "#F0E442", "black": "#000000",
}
CYCLE = [PALETTE[k] for k in ("blue", "orange", "green", "red", "purple", "cyan")]
BASELINE = "#7F7F7F"  # reference elements are grey, never a palette colour
# segment classes, as in the diagrams of Figures 1 and 2: hard brake, hard fast tier, optional escalation
SEG = {"brake": PALETTE["red"], "fast": PALETTE["blue"], "chunk": PALETTE["orange"]}
# one colour per design in every plot of the paper (the second machine is cyan wherever it appears)
POLICY = {"DIA": PALETTE["blue"], "Hard-first BG": PALETTE["orange"], "DIA+G": PALETTE["red"], "DIA+GR": PALETTE["green"],
          "FIFO": BASELINE, "Mean-budget": PALETTE["purple"], "AccIDK-EDF": PALETTE["black"]}
LABEL = 7.0  # direct labels and legends (6 in the three narrow panels of Figure 3)
SERIF = ["Charis SIL", "STIXGeneral", "TeX Gyre Termes", "Nimbus Roman", "Times New Roman", "DejaVu Serif"]


def _add_charis():
    """Register Charis SIL, the text face of the paper; its TrueType files ship with the TeX package charissil."""
    names = ["CharisSIL-Regular.ttf", "CharisSIL-Italic.ttf", "CharisSIL-Bold.ttf", "CharisSIL-BoldItalic.ttf"]
    try:
        found = [l.strip() for l in subprocess.run(["kpsewhich", *names], capture_output=True, text=True).stdout.splitlines() if l.strip()]
    except OSError:
        found = []
    for path in found:
        font_manager.fontManager.addfont(path)
    if len(found) != len(names):
        print("figstyle: Charis SIL not found through kpsewhich; falling back to", SERIF[1])


def use_style():
    mpl.use("Agg")
    logging.getLogger("fontTools.subset").setLevel(logging.ERROR)  # Charis carries a Graphite table that subsetting drops
    _add_charis()
    mpl.rcParams.update({
        "font.family": "serif", "font.serif": SERIF,
        "mathtext.fontset": "stix",  # STIX mathematics, as in the text
        "pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none",  # embed outlines, no Type 3 fonts
        "svg.hashsalt": "p3",  # stable SVG ids, so a re-run changes no bytes
        "font.size": 8, "axes.labelsize": 8, "axes.titlesize": 8, "legend.fontsize": 7.5,
        "xtick.labelsize": 7.5, "ytick.labelsize": 7.5,
        "figure.dpi": 200, "savefig.dpi": 600, "savefig.transparent": False,
        "axes.prop_cycle": mpl.cycler(color=CYCLE),
        "axes.spines.top": False, "axes.spines.right": False, "axes.linewidth": 0.6,
        "axes.grid": True, "axes.grid.axis": "y", "axes.axisbelow": True,
        "grid.color": "#DDDDDD", "grid.linewidth": 0.4,
        "lines.linewidth": 1.2, "lines.markersize": 3.5,
        "xtick.direction": "out", "ytick.direction": "out",
        "xtick.major.width": 0.6, "ytick.major.width": 0.6, "xtick.major.size": 2.5, "ytick.major.size": 2.5,
        "legend.frameon": False, "legend.handlelength": 1.4, "legend.columnspacing": 1.0, "legend.borderaxespad": 0.3,
    })


def along(xs, ys, n=12):
    """Points along a polyline in data coordinates, for check_labels."""
    pts = []
    for (x0, y0), (x1, y1) in zip(zip(xs, ys), zip(xs[1:], ys[1:])):
        pts += [(x0 + i / n * (x1 - x0), y0 + i / n * (y1 - y0)) for i in range(n + 1)]
    return pts


def check_labels(ax, points=(), pad_pt=3.5):
    """Fail if two text labels of `ax` overlap or a label comes within `pad_pt` points of one of `points` (data
    coordinates: marker centres and sampled lines). Call it once the figure is complete: it draws the final layout."""
    fig = ax.figure
    fig.canvas.draw()
    texts = [t for t in ax.texts if t.get_text()]
    boxes = [t.get_window_extent() for t in texts]
    for i, b in enumerate(boxes):
        for t, c in zip(texts[i + 1:], boxes[i + 1:]):
            assert not b.overlaps(c), f"labels overlap: {texts[i].get_text()!r} and {t.get_text()!r}"
    xy = ax.transData.transform(points) if len(points) else []
    for t, b in zip(texts, boxes):
        hit = [p for p in xy if b.padded(pad_pt * fig.dpi / 72).contains(*p)]
        assert not hit, f"label {t.get_text()!r} covers data at {ax.transData.inverted().transform(hit[0])}"


def save(fig, stem):
    """Write stem.pdf (for the manuscript) and stem.svg (for preview) without timestamps."""
    paths = []
    for ext, meta in (("pdf", {"CreationDate": None}), ("svg", {"Date": None})):
        fig.savefig(f"{stem}.{ext}", format=ext, metadata=meta)
        paths.append(os.path.basename(f"{stem}.{ext}"))
    plt.close(fig)
    return paths
