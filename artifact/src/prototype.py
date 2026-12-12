"""LIVE prototype dispatcher (revision 2): executes the cascade with real Ollama calls, one accelerator
segment at a time (non-preemptive segments). Same scheduling rules as sim.py:
  fifo  : FIFO over all segments, one-shot escalation (no isolation)
  edf   : EDF, escalation chunked inline with the job's decision deadline (AccIDK-EDF)
  mean  : as edf + token bucket at the calibrated mean escalation rate (Mean-budget)
  hfb   : hard-first EDF, escalation chunks only in the lowest-priority background lane (no server/admission)
  dia   : EDF + sporadic server (Q,P,P) with chunk gating + Lemma-1 admission + background lane + CUSUM
          (updated by promised escalations only, decision D1) + overrun safe mode (any hard segment > C_i or
          chunk > qbar disables escalation for safe_hold s)
  dia_nosafe : dia without the overrun safe mode
  hfb_safe   : hfb + overrun safe mode (the proposed default, "DIA" in the paper)
  fast_only  : hard-only reference: no escalation is ever admitted (the simulator's fast_only)
Every segment is logged with start/end, the previously executed model (switching transition), and the run
is accompanied by telemetry (load average, Ollama /api/ps, GPU 'Device Utilization %', top CPU processes)."""
import json, os, sys, threading, time, subprocess, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import llm
from sim import finish_bound

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TR = os.path.join(ROOT, "results/traces")
FAST, LARGE, BRAKE = "qwen2.5:3b-instruct", "qwen2.5:14b", "qwen2.5:0.5b-instruct"
OURS = {FAST, LARGE, BRAKE}


def brake_call():
    return llm._post("/api/generate", {"model": BRAKE, "prompt": "Obstacle ahead? Answer yes or no.", "stream": False,
                                       "keep_alive": "60m", "options": {"temperature": 0, "seed": 7, "num_predict": 1}})


def gpu_util():
    try:
        if sys.platform == "darwin":
            o = subprocess.run(["ioreg", "-r", "-d", "1", "-w", "0", "-c", "IOAccelerator"], capture_output=True, text=True, timeout=3).stdout
            i = o.find('"Device Utilization %"=')
            return int(o[i + 23:i + 26].split(",")[0].split("}")[0]) if i >= 0 else None
        o = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=3).stdout.split()
        return int(o[0]) if o else None
    except Exception:  # telemetry is best-effort; a missing tool must not stop a timing run
        return None


def ollama_ps():
    try:
        r = json.loads(llm.urllib.request.urlopen(llm.HOST + "/api/ps", timeout=3).read())
        return [(m["name"], m.get("expires_at", "")[11:19]) for m in r.get("models", [])]
    except Exception:
        return None


def top_procs():
    try:
        o = subprocess.run(["ps", "-Ao", "pcpu=,comm="], capture_output=True, text=True, timeout=3).stdout.splitlines()
        rows = sorted((float(l.split()[0]), " ".join(l.split()[1:])[-40:]) for l in o if l.strip())[-5:]
        return rows[::-1]
    except Exception:
        return None


class Telemetry(threading.Thread):
    def __init__(self, period=1.0):
        super().__init__(daemon=True); self.period = period; self.rows = []; self.stop = threading.Event()

    def run(self):
        k = 0
        while not self.stop.is_set():
            row = {"t": time.time(), "load1": os.getloadavg()[0] if hasattr(os, "getloadavg") else None, "gpu": gpu_util(), "ps": ollama_ps()}
            if k % 5 == 0:
                row["top"] = top_procs()
            self.rows.append(row); k += 1
            self.stop.wait(self.period)


class CoRunner(threading.Thread):
    """Rogue client that bypasses the dispatcher (violates exclusive accelerator access) in [t0, t1]."""
    def __init__(self, t_start, t0, t1):
        super().__init__(daemon=True); self.t_start, self.t0, self.t1 = t_start, t0, t1; self.calls = 0

    def run(self):
        while time.perf_counter() - self.t_start < self.t0:
            time.sleep(0.05)
        while time.perf_counter() - self.t_start < self.t1:
            llm.call(LARGE, llm.SYS_LARGE, "Please describe in detail how to clean the kitchen and order food.", 120)
            self.calls += 1


class Run:
    def __init__(self, policy, stream, cfg, corunner=None):
        self.policy, self.stream, self.C = policy, stream, cfg
        self.lock = threading.Condition(); self.ready = []
        self.log = []; self.done = False; self.jobs = {}; self.prev_model = None
        self.Q, self.P, self.qbar = cfg["Q"], cfg["P"], cfg["qbar"]
        self.active, self.cs, self.ds = False, 0.0, -1e9
        self.want_since = None
        self.srvq, self.bgq, self.inline = [], [], []
        self.bucket = [cfg.get("bucket_depth", 2.0), 0.0]
        self.cus, self.mode = [0.0], "nominal"
        self.safe_until = -1.0
        self.corunner = corunner

    def now(self): return time.perf_counter() - self.t0

    def ev(self, **k):
        k["t"] = self.now(); self.log.append(k)

    # ---------------- releases
    def releaser(self):
        C = self.C; H = C["horizon_s"]; evs = []
        k = 0
        while k * C["brake_period"] < H:
            evs.append((k * C["brake_period"], "brake", k)); k += 1
        for j, (ta, item) in enumerate(self.stream):
            evs.append((ta, "job", j))
        evs.sort()
        for ta, kind, k in evs:
            while self.now() < ta:
                time.sleep(min(0.002, max(0, ta - self.now())))
            with self.lock:
                if kind == "brake":
                    self.ready.append({"kind": "brake", "id": k, "rel": ta, "dl": ta + C["brake_deadline"]})
                else:
                    it = self.stream[k][1]
                    self.jobs[k] = {"id": k, "item": it, "rel": ta, "dl": ta + C["decision_deadline"], "fast": None,
                                    "esc": None, "state": "none", "text": "", "chunks": 0, "allow": 0, "lane": None}
                    self.ready.append({"kind": "fast", "id": k, "rel": ta, "dl": ta + C["fast_deadline"]})
                    threading.Timer(max(0, ta + C["decision_deadline"] - C["commit_margin"] - self.now()), self.commit, args=(k,)).start()
                self.lock.notify()
        time.sleep(C["decision_deadline"] + 0.5)
        with self.lock:
            self.done = True; self.lock.notify()

    def commit(self, k):
        with self.lock:
            j = self.jobs[k]; f = j["fast"]
            if j["state"] == "done":
                src, pred = "large", j["esc"]
            elif f is not None and f["conf"] >= self.C["theta"]:
                src, pred = "fast", f["pred"]
            else:
                src, pred = "fallback", None
            self.ev(e="commit", job=k, src=src, pred=pred, label=j["item"]["label"], state=j["state"], lane=j["lane"],
                    lconf=j.get("lconf"))

    # ---------------- policy helpers
    def in_safe(self):
        return self.policy in ("dia", "hfb_safe") and self.now() < self.safe_until

    def enter_safe(self, why):
        if self.policy not in ("dia", "hfb_safe"):
            return
        t = self.now()
        self.ev(e="overrun_trigger", why=why)
        if t >= self.safe_until:
            self.ev(e="safe_enter", why=why)
        self.safe_until = t + self.C["safe_hold"]
        for q in self.srvq + self.bgq:
            self.jobs[q]["state"] = "aborted"
        self.srvq.clear(); self.bgq.clear(); self.active = False

    def observe(self, exceed):
        if self.policy in ("dia", "dia_nosafe") and self.mode == "nominal":
            s = self.cus; p0, p1 = self.C["cusum_p0"], self.C["cusum_p1"]
            s[0] = max(0.0, s[0] + (math.log(p1 / p0) if exceed else math.log((1 - p1) / (1 - p0))))
            if s[0] > self.C["cusum_h"]:
                self.mode = "degraded"; self.ev(e="drift_alarm")

    def trigger(self, k, t):
        j = self.jobs[k]; C = self.C; pol = self.policy
        if pol == "fast_only":
            j["state"] = "rejected"; return
        if self.in_safe():
            j["state"] = "rejected"; return
        if pol in ("fifo", "edf"):
            j["state"] = "queued"; j["lane"] = "inline"; self.inline.append(k); return
        if pol == "mean":
            tok = min(C.get("bucket_depth", 2.0), self.bucket[0] + (t - self.bucket[1]) * C["p_hat"] / C["T_I"]); self.bucket[1] = t
            if tok >= 1:
                self.bucket[0] = tok - 1; j["state"] = "queued"; j["lane"] = "inline"; self.inline.append(k)
            else:
                self.bucket[0] = tok; j["state"] = "rejected"
            return
        if pol in ("hfb", "hfb_safe") or self.mode == "degraded":
            j["state"] = "background"; j["lane"] = "bg"; self.bgq.append(k); return
        backlog = sum(self.jobs[q]["allow"] - self.jobs[q]["chunks"] for q in self.srvq)
        fin = finish_bound(t, self.active, self.cs, self.ds, self.Q, self.P, self.qbar, backlog + C["allow_chunks"])
        if fin <= j["dl"] - C["commit_margin"]:
            j["allow"] = C["allow_chunks"]; j["state"] = "queued"; j["lane"] = "guar"; self.srvq.append(k); self.ev(e="admit", job=k, fin=fin)
            if not self.active and self.want_since is None:
                self.want_since = t
        else:
            j["state"] = "background"; j["lane"] = "bg"; self.bgq.append(k); self.ev(e="background", job=k, fin=fin)

    def pick(self):
        t = self.now(); C = self.C; mu = C["commit_margin"]
        for lst in (self.inline, self.bgq, self.srvq):
            for q in list(lst):
                if t >= self.jobs[q]["dl"] - mu:
                    lst.remove(q); self.jobs[q]["state"] = "aborted"
        if self.policy in ("dia", "dia_nosafe"):
            if self.active and (self.cs < self.qbar or not self.srvq):
                self.active = False
            if not self.srvq:
                self.want_since = None
            elif not self.active and self.want_since is None:
                self.want_since = t
            if not self.active and self.srvq and t >= max(self.ds, self.want_since):
                # rule S1 (revised): the job is released at max(previous deadline, enqueue time), not at the decision point
                rel_s = max(self.ds, self.want_since)
                self.active, self.cs, self.ds = True, self.Q, rel_s + self.P
                self.want_since = None
        hard = list(self.ready)
        if self.policy == "fifo":
            cand = [(r["rel"], 0, r) for r in hard] + [(self.jobs[q]["esc_rel"], 1, {"kind": "one", "id": q}) for q in self.inline]
        else:
            cand = [(r["dl"], 0, r) for r in hard]
            if self.policy in ("edf", "mean"):
                cand += [(self.jobs[q]["dl"], 1, {"kind": "chunk", "id": q, "lane": "inline"}) for q in self.inline]
            elif self.policy in ("dia", "dia_nosafe") and self.active:
                cand.append((self.ds, 1, {"kind": "chunk", "id": self.srvq[0], "lane": "guar"}))
        if not cand and self.bgq:
            med = C["chunk_med"]
            def fits(q): return self.jobs[q]["dl"] - mu - t >= max(0, C["allow_chunks"] - self.jobs[q]["chunks"]) * med
            started = [q for q in self.bgq if self.jobs[q]["chunks"] > 0 and fits(q)]
            feas = started or [q for q in self.bgq if fits(q)]
            if feas:
                cand.append((0, 3, {"kind": "chunk", "id": max(feas, key=lambda q: self.jobs[q]["dl"]), "lane": "bg"}))
        if not cand:
            return None
        cand.sort(key=lambda c: (c[0], c[1]))
        return cand[0][2]

    def seg_log(self, kind, model, ts, te, **k):
        self.ev(e="seg", kind=kind, model=model, prev=self.prev_model, start=ts, end=te, dur=te - ts, **k)
        self.prev_model = model

    def dispatcher(self):
        C = self.C
        while True:
            with self.lock:
                r = self.pick()
                if r is None:
                    if self.done and not self.ready:
                        return
                    self.lock.wait(0.005); continue
                if r["kind"] in ("brake", "fast"):
                    self.ready.remove(r)
                elif r["kind"] == "one":
                    self.inline.remove(r["id"])
            ts = self.now()
            if r["kind"] == "brake":
                brake_call(); te = self.now(); d = te - ts
                self.seg_log("brake", BRAKE, ts, te, id=r["id"], rel=r["rel"], dl=r["dl"], miss=te > r["dl"] + 1e-6, over=d > C["C_brake"])
                if d > C["C_brake"]:
                    with self.lock: self.enter_safe("brake_overrun")
            elif r["kind"] == "fast":
                j = self.jobs[r["id"]]
                out = llm.call(FAST, llm.SYS_FAST, j["item"]["text"], 6, logprobs=True, keep_alive="60m"); te = self.now(); d = te - ts
                self.seg_log("fast", FAST, ts, te, id=r["id"], rel=r["rel"], dl=r["dl"], miss=te > r["dl"] + 1e-6,
                             over=d > C["C_fast"], pred=out["pred"], conf=out.get("conf"), label=j["item"]["label"], item=j["item"]["id"])
                with self.lock:
                    j["fast"] = {"pred": out["pred"], "conf": out.get("conf", 0.0)}
                    if d > C["C_fast"]:
                        self.enter_safe("fast_overrun")
                    if out.get("conf", 0.0) < C["theta"] and te < j["dl"] - C["commit_margin"]:
                        j["esc_rel"] = te; self.trigger(r["id"], te)
            elif r["kind"] == "one":
                j = self.jobs[r["id"]]
                out = llm.call(LARGE, llm.SYS_LARGE, j["item"]["text"], 80, keep_alive="60m"); te = self.now()
                self.seg_log("oneshot", LARGE, ts, te, id=r["id"])
                with self.lock:
                    j["esc"] = out["pred"]; j["state"] = "done" if te <= j["dl"] - C["commit_margin"] else "late"
            else:
                k = r["id"]; j = self.jobs[k]
                generation = j.get("generation")
                if generation is None:
                    generation = j["generation"] = llm.ChunkGeneration(LARGE, j["item"]["text"], C["chunk"])
                resp, _ = generation.step(); te = self.now(); d = te - ts
                with self.lock:
                    j["text"] = generation.text; j["chunks"] += 1
                    fin = generation.reason is not None
                    if r["lane"] == "guar":
                        self.cs -= d
                    self.seg_log("chunk", LARGE, ts, te, id=k, lane=r["lane"], pos=j["chunks"] - 1, over=d > self.qbar, fin=fin, stop_reason=generation.reason, gen_tokens=generation.tokens, generation_contract=llm.GENERATION_CONTRACT)
                    lst = {"guar": self.srvq, "bg": self.bgq, "inline": self.inline}[r["lane"]]
                    if d > self.qbar:
                        self.enter_safe("chunk_overrun")
                    if j["state"] == "aborted":
                        pass
                    elif fin:
                        j["esc"] = llm.parse_label(j["text"]); j["state"] = "done" if te <= j["dl"] - C["commit_margin"] else "late"
                        if k in lst: lst.remove(k)
                        if r["lane"] == "guar":  # D1: the drift monitor observes promised escalations only (Method 3.3)
                            self.observe(j["chunks"] > C["allow_chunks"])
                    elif r["lane"] == "guar" and j["chunks"] >= j["allow"]:
                        if k in lst: lst.remove(k)
                        j["state"] = "aborted"; self.observe(True); self.ev(e="esc_exhausted", job=k)

    def go(self):
        if self.policy in ("dia", "dia_nosafe") and self.C.get("generation_contract") != llm.GENERATION_CONTRACT:
            raise ValueError("promise lane requires fresh matched calibration; see GENERATION_CONTRACT.md")
        self.log.append({"e": "generation_contract", "version": llm.GENERATION_CONTRACT, "t": 0})
        tel = Telemetry(); tel.start()
        self.t0 = time.perf_counter()
        if self.corunner:
            cr = CoRunner(self.t0, *self.corunner); cr.start()
        th = [threading.Thread(target=self.releaser), threading.Thread(target=self.dispatcher)]
        [t.start() for t in th]; [t.join() for t in th]
        time.sleep(0.3); tel.stop.set(); tel.join(timeout=5)
        self.log.append({"e": "telemetry", "rows": tel.rows, "t": 0})
        if self.corunner:
            self.log.append({"e": "corunner", "calls": cr.calls, "window": list(self.corunner), "t": 0})
        return self.log
