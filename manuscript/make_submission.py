"""Build the flat submission package for Elsevier's Editorial Manager, which cannot process subfolders.

usage: python make_submission.py [OUTDIR]        (default: submission/ next to this file; build main.tex and
                                                  supplementary.tex first, e.g. with latexmk)
Writes manuscript.tex (every \\input inlined, only the macros it uses), manuscript.bbl, references.bib, one PDF per
figure panel named Figure_<n>[a-c].pdf, highlights.txt, Supplementary_material.pdf and manuscript.pdf, plus a copy of
main.pdf under its original name so the supplement's cross-document links resolve. It then recompiles the flat copy,
checks that it has as many pages as main.pdf (read from the PDF, not from a build log), and lists every placeholder
still to fill.
"""
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "submission"))
PLACEHOLDERS = ["[NAME OF TOOL/SERVICE]", "(placeholder)", "example.org", "[repository and DOI", "[Funding sources",
                "[To be confirmed", "Author One", "Author Two"]


def read(rel):
    with open(os.path.join(HERE, rel), encoding="utf-8") as f:
        return f.read()


def inline(text):
    """Replace \\input{x} on uncommented lines with the file's (recursively inlined) contents."""
    out = []
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("%"):
            out.append(line)
            continue
        out.append(re.sub(r"\\input\{([^}]+)\}", lambda m: inline(read(m.group(1) if m.group(1).endswith(".tex") else m.group(1) + ".tex")).rstrip("\n"), line))
    return "".join(out)


def pages(log):
    m = re.search(r"Output written on .*?\((\d+) pages?", open(log, encoding="latin-1").read())
    return int(m.group(1)) if m else None


def pdf_pages(path):
    """Page count read from the PDF itself, so a stale build log cannot set the reference."""
    for mod in ("pypdf", "PyPDF2"):
        try:
            return len(getattr(__import__(mod), "PdfReader")(path).pages)
        except Exception:
            pass
    try:
        out = subprocess.run(["pdfinfo", path], capture_output=True, text=True, check=True).stdout
        m = re.search(r"^Pages:\s+(\d+)", out, re.M)
        if m:
            return int(m.group(1))
    except Exception:
        pass
    log = os.path.splitext(path)[0] + ".log"
    return pages(log) if os.path.exists(log) else None


tex = inline(read("main.tex"))
# keep only the generated macros the manuscript uses (the artifact writes ~2400 for main text and supplement)
macro_line = re.compile(r"^\\newcommand\{\\(\w+)\}\{.*\}\n", re.M)
names = set(macro_line.findall(tex))
body = macro_line.sub("", tex)
used = {n for n in names if re.search(r"\\" + n + r"(?![A-Za-z])", body)}
tex = macro_line.sub(lambda m: m.group(0) if m.group(1) in used else "", tex)

if os.path.isdir(OUT):
    shutil.rmtree(OUT)
os.makedirs(OUT)

# one file per figure panel, named in order of appearance (JSA guide: logical names, no multi-graph files)
figs = list(re.finditer(r"\\begin\{(figure\*?)\}.*?\\end\{\1\}", tex, re.S))  # column and full-width figures
for i, fm in enumerate(figs, 1):
    paths = re.findall(r"\\includegraphics(?:\[[^]]*\])?\{([^}]+)\}", fm.group(0))
    for j, p in enumerate(paths):
        name = f"Figure_{i}{'abcdefgh'[j] if len(paths) > 1 else ''}.pdf"
        shutil.copy(os.path.join(HERE, p), os.path.join(OUT, name))
        tex = tex.replace("{" + p + "}", "{" + name + "}", 1)
code = "\n".join(l for l in tex.splitlines() if not l.lstrip().startswith("%"))
assert not re.search(r"figs/|figures/|generated/|sections/", code), "a subfolder path survived flattening"

# a stale main.bbl silently turns citations into "?"; refuse to package one
bbl = read("main.bbl")
cited = {k.strip() for m in re.finditer(r"\\cite[a-zA-Z]*\{([^}]+)\}", code) for k in m.group(1).split(",") if k.strip()}
present = set(re.findall(r"\\bibitem\{([^}]+)\}", bbl))
missing = sorted(cited - present)
assert not missing, f"main.bbl is stale or incomplete (missing {', '.join(missing)}); rebuild the paper before packaging"

with open(os.path.join(OUT, "manuscript.tex"), "w", encoding="utf-8", newline="\n") as f:
    f.write(tex)
for src, dst in (("references.bib", "references.bib"), ("main.bbl", "manuscript.bbl"), ("highlights.txt", "highlights.txt"),
                 ("supplementary.pdf", "Supplementary_material.pdf"), ("main.pdf", "manuscript.pdf")):
    shutil.copy(os.path.join(HERE, src), os.path.join(OUT, dst))
# the supplement's xr-hyper links are compiled against the name "main.pdf"; keep that target next to the renamed copy
shutil.copy(os.path.join(HERE, "main.pdf"), os.path.join(OUT, "main.pdf"))

# self-check: the flat copy compiles on its own to the same number of pages
for _ in range(2):
    subprocess.run(["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "manuscript.tex"], cwd=OUT,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
flat, orig = pages(os.path.join(OUT, "manuscript.log")), pdf_pages(os.path.join(HERE, "main.pdf"))
assert orig is not None, "cannot read the page count of main.pdf"
undefined = bool(re.search(r"(Reference|Citation) `[^']*' on page \d+ undefined|There were undefined references",
                           open(os.path.join(OUT, "manuscript.log"), encoding="latin-1").read()))
for ext in (".aux", ".log", ".out", ".blg", ".fls", ".fdb_latexmk", ".spl", ".abs"):
    p = os.path.join(OUT, "manuscript" + ext)
    if os.path.exists(p):
        os.remove(p)
assert flat == orig and not undefined, f"flat copy: {flat} pages (main.pdf: {orig}), undefined refs: {undefined}"

print(f"wrote {OUT}: {len(os.listdir(OUT))} files, {len(figs)} figures, {len(used)} macros, {flat} pages (same as main.pdf)")
todo = [p for p in PLACEHOLDERS if p in tex]
if todo:
    print("TO FILL BEFORE SUBMITTING:", "; ".join(todo))
