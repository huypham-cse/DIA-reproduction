# Incident log (B)

Machine reserved by user confirmation on 2026-12-03, approximately 22:03 +07. Fresh run on Apple M5 Max / 128 GB; historical environment lists 64 GB, so exact machine identity is not asserted. Ollama 0.30.10 / Python 3.14.6; actual model digests recorded by driver. Full sweeps are sequential and calibrate independently.

| time | run tag | event | action |
|---|---|---|---|
| 2026-12-03 22:03 +07 | preflight | User confirmed dedicated run window. Spotlight mds_stores ~99% of one CPU and some UI background activity still observed; no foreign Ollama models active. | No unrelated process stopped. Preserve telemetry and record this environmental limitation for analysis. |

All scheduled runs, including misses and overruns, are retained. Smoke data are separate under `_sanity` and not included as experimental evidence.

Execution source: branch `experiments`, commit `01318fe2cd4dfed5ba9fc62517712336cfc4e6bf`. Original driver and JSON design files are unchanged. The external wrapper runs the load sweep then chunk sweep sequentially and performs read-only completion checks.

Post-run telemetry audit (2026-12-04 +07): 6466 samples; no foreign model names or foreign-activity waits observed. Spotlight mds_stores appears in 1324 top-process samples (55.6–237.5% CPU); UI/background activity remained present. Thus user reservation must not be described as an otherwise idle/clean OS. All runs are retained without rerunning.
