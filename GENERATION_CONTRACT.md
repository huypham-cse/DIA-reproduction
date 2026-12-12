# Generation contract and evidence versions

The December 10 revision implements `chunk-v3-cap80-answer-eos` in `artifact/src/llm.py::ChunkGeneration`.
Both `chunked_large`, `live_campaign.chunked_measure` (including Session-3 chunk calibration) and the live dispatcher use it.

Generation requests use the same raw Qwen prompt, prefix, temperature 0, seed 7, stop token and 60-minute keep-alive. Each call requests `min(k, 80 - generated_tokens)` output tokens. After the call completes, generation stops on EOS, fewer tokens than requested, the Answer pattern plus trailing whitespace, or the cumulative cap. Answer parsing uses the same `parse_label`. The live scheduler may separately abort on expiry, safe mode or promise allowance exhaustion. Completion at the final allowed chunk is successful; an unfinished generation at that boundary is aborted. A token count outside the requested range is rejected.

## Historical evidence

All existing raw traces remain unchanged. Isolated `chunked_large` calibration used a nominal cumulative 80-token loop and Answer stopping, but did not shrink the final request to the remaining budget. Campaign calibration used a nominal 80-token loop with EOS/short chunk/600-character stopping. Historical live chunk generation had EOS/short chunk/600-character stopping, without the cumulative cap. Historical promise runs also used the disclosed older server-release rule. None is a matched v3 calibration or a v3 live experiment.

Saved-trace analysis reproduces historical observations, including 39 versus 4 misses, rather than estimating the new executor's performance. Recomputed quantiles do not change generation semantics. Newly generated calibration rows and run metadata carry a version; cached historical calibration is refused for a new campaign. `Run.go` refuses a promise-lane execution with an unversioned configuration. A version string records provenance; it does not establish the population or timing assumptions.

## Partial promise sizing and completed no-server protocol

The reviewed v3 role-sizing session stopped after six provisional calibrations and zero evaluations. Its unchanged k=8 6/7/8-s grid has 24,840 candidates, 19,497 hard-test passes reported by the archived floating-point implementation and no sizing-gate passes at C_B=.348, C_F=.547, qbar=.979 and allowance 4. The gate subtracts the full fast-tier bound from the decision budget. Its zero passes follow from the service-time comparison independently of the numerical hard-pass count; no margin, allowance, slow segment or historical outcome is removed.

The `run_m5_noserver.py` v4 profile separates default-DIA chunk/injection evaluations from promise sizing. It freezes fast/decision deadlines at 3/6 s, uses measurement-only calibration and checks the common no-server brake deadline for all k. Explicit checked lineage can preserve the single supplied six-calibration cohort without relabelling original records or selecting bounds across sessions. The frozen plan and input streams are in the archived run directory under `artifact/results/m5-reruns/`. A separate 9-s promise test remains a proposal requiring both hard and admission checks and live data; it is not automatically enabled.

The completed `m5-noserver-20261210-review` session used source commit `eef2293`: 15 no-server evaluations, 9 calibration logs (6 inherited from one audited parent and 3 newly measured at k=16), and 0 promise-service runs. Six chunk comparisons had no brake/fast miss; the three injection triplets had mixed paired brake-miss effects. Full counts and realized co-runner calls are reported separately in supplementary Section S15 and `artifact/validation/noserver-v4-audit.json`.

Historical results, stopped parent sessions and the completed revised-executor cohort remain separate. The completed no-server observations do not validate revised-executor promise service or physical robot safety. The negative promise grid and deferred five service runs remain explicit.
