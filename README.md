# Brake First, Think Later

The paper and supplement are in [manuscript](manuscript/). The table below links each empirical comparison to the saved evidence. In historical CSVs, the policy keys for Hard-first BG, default DIA and DIA+G are respectively `hfb`, `hfb_safe` and `dia`.

| Comparison | Saved evidence | How to read it |
|---|---|---|
| Tight overload | [Tight configuration](artifact/results/tight_config.csv) | Historical simulation. Useful and wrong are fractions of all inputs. Misses are totals across ten seeds. |
| Chunk size and timing | [Historical chunk sweep](manuscript/generated/tab_live3_chunk.tex) and [revised calibration](manuscript/generated/tab_v4_bounds.tex) | Historical grid minima are analytical. The historical live chunk comparisons used a common 1.5-s brake deadline. Read revised bounds separately. |
| Response to interference | [Historical per-run counts](artifact/results/review_injection.csv) and [revised per-run audit](artifact/validation/noserver-v4-audit.json) | Compare policies within a repetition. The stopping rules and interference protocols distinguish the cohorts. |
| Policy ablations | [Ablation table](manuscript/generated/tab_ablation.tex) | The one-shot variant belongs to the reservation design. Hard-first BG is the control for suspension in default DIA. |

## Reproduce the paper

Use Python 3.12 and install the pinned analysis dependencies. For the paper build, use pdfLaTeX, BibTeX and a TeX distribution with the Elsevier CAS templates, Charis SIL, STIX, Inconsolata, TikZ, and the packages imported by the LaTeX sources. The publication PDFs were built with MiKTeX 25.12.

Run these commands from the repository root:

```sh
python -m pip install -r artifact/requirements.txt
python artifact/build.py all
python artifact/build.py paper
```

The first build target recomputes the analysis, tables and plots from the saved data and checks manuscript claims. The second builds the main PDF and then the supplement so that their cross-document links resolve. To regenerate tables and macros from the saved CSVs without rerunning the simulations, use `python artifact/build.py render`. To check the claims against the included outputs, use `python artifact/build.py claims`. None of these commands makes model calls.

## Data and live-system protocols

See [the generation contract](GENERATION_CONTRACT.md) for the distinction between historical and revised stopping rules. The revised no-server session `m5-noserver-20261210-review` contains 15 evaluations, 9 calibration logs (6 inherited and 3 new), and 0 promise-service runs. Its acquisition source commit is `eef2293`; its saved configuration, inputs and raw logs are under [artifact/results/m5-reruns](artifact/results/m5-reruns/). The archived hard-test and promise-sizing outcomes are in [the partial-cohort record](artifact/validation/partial-reviewed-20261210.json).

All six chunk-comparison runs met brake and fast deadlines. Injection brake misses were DIA `[0,1,1]`, Hard-first BG `[0,5,0]`, and Fast-only `[0,0,0]`; actual co-runner calls differed. The mixed paired effects are separate from the historical 39-to-4 result. The earlier k=8 6/7/8-s promise grid still has zero admission passes; five promise-service evaluations remain deferred. No additional live run is required to reproduce the published tables.

The revised-cohort verification and recount can also be run independently from the repository root:

```sh
python artifact/src/analyze_noserver_cohort.py
```

This checks trace flags, decision outcomes, source and dataset hashes, then regenerates the revised-executor tables. The [acquisition snapshot](artifact/provenance/m5-noserver-20261210-review/render.py) preserves the signed renderer used when the cohort was recorded. The current renderer produces the paper tables. The collection scripts and their configurations remain under [artifact/src](artifact/src/) for readers who want to inspect the live protocol. Fresh timing results depend on the hardware, runtime and model digests.
