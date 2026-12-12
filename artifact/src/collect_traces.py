"""`make traces`: collect REAL per-request timing/correctness traces from local Ollama models.
Expensive (~40 min on an M5 Max); results cached in results/traces/*.jsonl and never touched by `make all`."""
import json, os, sys, threading, time, subprocess, platform
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import llm
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); TR = os.path.join(ROOT, "results/traces")
ITEMS = [json.loads(l) for l in open(os.path.join(ROOT, "data/hwu_sample.jsonl"))]
FAST = ["qwen2.5:3b-instruct", "qwen2.5:0.5b-instruct"]; LARGE = ["qwen2.5:14b", "qwen2.5:7b"]
def done(name): return os.path.exists(os.path.join(TR, name + ".done"))
def write(name, rows):
    with open(os.path.join(TR, name + ".jsonl"), "w") as f:
        for r in rows: f.write(json.dumps(r) + "\n")
    open(os.path.join(TR, name + ".done"), "w").write(time.strftime("%Y-%m-%dT%H:%M:%S"))
    print(name, len(rows), "rows", flush=True)
def _cpu_mem():
    if sys.platform == "darwin":
        return (subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip(),
                int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout))
    if not os.path.exists("/proc/meminfo"):
        return platform.processor() or None, None  # neither macOS nor Linux: not a supported measurement host
    cpu = next((l.split(":", 1)[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name")), platform.processor())
    mem = next(int(l.split()[1]) * 1024 for l in open("/proc/meminfo") if l.startswith("MemTotal"))
    return cpu, mem
def _gpu():
    if sys.platform == "darwin":
        return None  # Apple GPU: unified memory, recorded through cpu/mem_bytes
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"], capture_output=True, text=True)
    except FileNotFoundError:
        return None
    return r.stdout.strip() or None
def env():
    cpu, mem = _cpu_mem()
    try:
        up = subprocess.run(["uptime"], capture_output=True, text=True).stdout.strip()
    except FileNotFoundError:
        up = None
    e = {"start": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "uptime": up,
         "cpu": cpu, "ncpu": os.cpu_count(), "mem_bytes": mem, "gpu": _gpu(),
         "os": platform.platform(), "ollama": None}
    import urllib.request
    e["ollama_version"] = json.loads(urllib.request.urlopen(llm.HOST + "/api/version").read())["version"]
    return e
def main():
    os.makedirs(TR, exist_ok=True); meta = {"env_start": env()}
    if not done("cold"):
        rows = []
        for m in FAST + LARGE:
            sysm, npred = (llm.SYS_FAST, 6) if m in FAST else (llm.SYS_LARGE, 80)
            for rep in range(5):
                llm.unload(m); time.sleep(1.0)
                r = llm.call(m, sysm, ITEMS[rep]["text"], npred, keep_alive="5m"); r["rep"] = rep; r["cold"] = True; rows.append(r)
                r2 = llm.call(m, sysm, ITEMS[rep]["text"], npred, keep_alive="5m"); r2["rep"] = rep; r2["cold"] = False; rows.append(r2)
            llm.unload(m)
        write("cold", rows)
    for m in FAST:
        name = "fast_" + m.replace(":", "_")
        if done(name): continue
        llm.call(m, llm.SYS_FAST, "warm up", 6, logprobs=True)
        rows = []
        for it in ITEMS:
            r = llm.call(m, llm.SYS_FAST, it["text"], 6, logprobs=True); r.update(id=it["id"], label=it["label"], t_wall=time.time()); rows.append(r)
        write(name, rows)
    for m in LARGE:
        name = "large_" + m.replace(":", "_")
        if done(name): continue
        llm.call(m, llm.SYS_LARGE, "warm up", 20)
        rows = []
        for it in ITEMS:
            r = llm.call(m, llm.SYS_LARGE, it["text"], 80); r.update(id=it["id"], label=it["label"], t_wall=time.time()); rows.append(r)
        write(name, rows)
    if not done("interference"):
        # fast-tier latency while the large model is continuously generating on the same GPU
        fm, lm = FAST[0], LARGE[0]; stop = threading.Event(); bg = []
        llm.call(fm, llm.SYS_FAST, "warm", 6); llm.call(lm, llm.SYS_LARGE, "warm", 10)
        def hammer():
            k = 300
            while not stop.is_set():
                r = llm.call(lm, llm.SYS_LARGE, ITEMS[k % len(ITEMS)]["text"], 80); r["phase"] = "bg_large"; r["t_wall"] = time.time(); bg.append(r); k += 1
        th = threading.Thread(target=hammer); th.start(); time.sleep(1.0); rows = []
        for it in ITEMS[:200]:
            r = llm.call(fm, llm.SYS_FAST, it["text"], 6, logprobs=True); r.update(id=it["id"], label=it["label"], phase="fast_under_large", t_wall=time.time()); rows.append(r)
        stop.set(); th.join(); rows += bg
        # large-model latency at concurrency c (c simultaneous clients)
        for c in (1, 2, 4):
            res = []; lock = threading.Lock()
            def worker(idx):
                for j in range(idx, 64, c):
                    t_sub = time.time(); r = llm.call(lm, llm.SYS_LARGE, ITEMS[400 + j]["text"], 80)
                    r.update(id=ITEMS[400 + j]["id"], label=ITEMS[400 + j]["label"], phase=f"conc{c}", t_sub=t_sub)
                    with lock: res.append(r)
            ths = [threading.Thread(target=worker, args=(i,)) for i in range(c)]
            [t.start() for t in ths]; [t.join() for t in ths]; rows += res
        write("interference", rows)
    if not done("chunked"):
        rows = []
        for ch in (4, 8, 16):
            for it in ITEMS[600:660]:
                t0 = time.perf_counter(); r = llm.chunked_large(LARGE[0], it["text"], chunk=ch); r["wall_s"] = time.perf_counter() - t0
                r.update(id=it["id"], label=it["label"], chunk=ch); rows.append(r)
        write("chunked", rows)
    meta["env_end"] = env(); json.dump(meta, open(os.path.join(TR, "collection_env.json"), "w"), indent=1)
if __name__ == "__main__": main()
