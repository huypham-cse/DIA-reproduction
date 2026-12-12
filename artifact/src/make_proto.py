"""Build the live-prototype stream (burst scenario, 150 s) and config from the cached fast-tier trace."""
import json, os, random
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
B = json.load(open(os.path.join(ROOT, "src/base_config.json")))
fast = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(ROOT, "results/traces/fast_qwen2.5_3b-instruct.jsonl"))}
ids = sorted(fast); rng = random.Random(B["split_seed"]); rng.shuffle(ids)
n = len(ids); calA, test = ids[: n // 6], ids[n // 3:]
theta = 1.0
for t in sorted({fast[i]["conf"] for i in calA}):
    acc = [fast[i] for i in calA if fast[i]["conf"] >= t]
    if acc and sum(x["pred"] == x["label"] for x in acc) / len(acc) >= B["precision_target"]: theta = t; break
U = [i for i in test if fast[i]["conf"] < theta]
H = 150.0; r2 = random.Random(77); s = []; t = 1.0
while t < H - 5:
    burst = (t % 50.0) >= 20.0 and (t % 50.0) < 37.0
    s.append((round(t, 4), r2.choice(U) if burst else r2.choice(test))); t += B["T_I"] * (1 + r2.random() * B["jitter"])
json.dump(s, open(os.path.join(ROOT, "src/proto_stream.json"), "w"))
cfg = {k: B[k] for k in ("brake_period", "brake_deadline", "T_I", "fast_deadline", "decision_deadline", "commit_margin", "Q", "P", "chunk")}
cfg.update({"theta": theta, "qbar": 0.40, "allow_chunks": 4, "horizon_s": H, "fast_model": "qwen2.5:3b-instruct",
            "large_model": "qwen2.5:14b", "brake_model": "qwen2.5:0.5b-instruct"})
json.dump(cfg, open(os.path.join(ROOT, "src/proto_config.json"), "w"), indent=1)
print("theta", theta, "jobs", len(s), "uncertain in stream", sum(fast[i]["conf"] < theta for _, i in s))
