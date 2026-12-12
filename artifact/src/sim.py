"""Trace-driven discrete-event simulator of one non-preemptive accelerator (revision 2).

Hard tasks: periodic brake-perception task and the fast-tier inference of every job (one NP segment each).
Escalations: chunked (NP chunks) or one-shot. Server: sporadic EDF server (Q, P, P) with chunk gating.
Background lane: lowest priority, no budget. Optional soft tenant (level between server and background).
Per-segment execution times are sampled from execution-time distributions measured INSIDE the live
dispatcher (in-situ calibration runs); per-item confidence, labels, chunk counts and large-model labels are
REAL measurements. Burst/drift/stress perturbations are synthetic and seeded.
"""
import math
from stats import empirical_quantile

SERVER_POLICIES = ("dia", "dia_r", "dia_noadmit", "dia_nobg", "dia_nodrift", "dia_oneshot", "dia_nosafe", "idk_wc", "idk_wc_bg")
INLINE_POLICIES = ("edf_inline", "mean_budget")
BG_POLICIES = ("dia", "dia_r", "dia_nodrift", "dia_nosafe", "dia_oneshot", "idk_wc_bg", "hfb", "hfb_safe")
SAFE_POLICIES = ("hfb_safe", "dia", "dia_r", "dia_nobg", "dia_nodrift", "dia_noadmit", "dia_oneshot")


class Item:
    __slots__ = ("id", "label", "fpred", "conf", "N", "lpred", "lconf", "lo_N", "lo_pred", "lo_conf", "hard")

    def __init__(self, **k):
        for a in self.__slots__:
            setattr(self, a, k.get(a))


def finish_bound(t, active, cs, ds, Q, P, qbar, n):
    """Lemma 1 (Server finish bound): latest completion of n chunks queued (FIFO) in a backlogged sporadic server.
    Requires Q >= qbar. If a server job is active with budget cs and deadline ds it completes
    floor(cs/qbar) chunks by ds; each later job (separated by P, deadline +P) completes floor(Q/qbar)."""
    m = int(Q // qbar)
    assert m >= 1, "Lemma 1 requires Q >= qbar"
    if active:
        m0 = int(cs // qbar)
        if n <= m0:
            return ds
        return ds + math.ceil((n - m0) / m) * P
    a1 = max(t, ds)
    return a1 + math.ceil(n / m) * P


def cusum(state, x, p0, p1, h):
    state[0] = max(0.0, state[0] + (math.log(p1 / p0) if x else math.log((1 - p1) / (1 - p0))))
    return state[0] > h


def simulate(policy, stream, cfg, ex, rng, horizon, scen=None, trace=None):
    """stream: list of (release, Item, chunk_scale, use_label_only).  ex: execution-time sampler
    object with methods brake(rng), fast(rng), chunk(rng, pos), oneshot(rng).  scen: dict of scenario
    knobs (tenant, stress windows, re-prefill probability). trace: optional list that receives rule-level events
    (server release/end, chunk start, safe mode, rejection) for the proof-to-code tests; it never changes the outcome."""
    scen = scen or {}
    th, Q, P, qbar = cfg["theta"], cfg["Q"], cfg["P"], cfg["qbar"]
    D, mu = cfg["decision_deadline"], cfg["commit_margin"]
    CB, CF = cfg["C_brake"], cfg["C_fast"]
    med = cfg["chunk_med"]
    allow_nom = scen.get("allow_override", cfg["allow_chunks"])
    allow_wc = cfg["allow_chunks_wc"]
    infl = scen.get("inflate", [])  # list of (t0, t1, factor)
    p_re = scen.get("reprefill", 0.0)
    infl_c = scen.get("inflate_chunk", [])

    def cfactor(t):
        for a, b, f in infl_c:
            if a <= t < b:
                return f
        return 1.0

    def factor(t):
        for a, b, f in infl:
            if a <= t < b:
                return f
        return 1.0

    # ---------------- releases
    rel = []
    k = 0
    while k * cfg["brake_period"] < horizon:
        t = k * cfg["brake_period"]
        rel.append((t, 0, {"kind": "brake", "rel": t, "dl": t + cfg["brake_deadline"]}))
        k += 1
    if scen.get("tenant"):
        cT, TT = scen["tenant"]
        k = 0
        while k * TT < horizon:
            t = k * TT + 0.37 * TT  # phase offset
            rel.append((t, 2, {"kind": "tenant", "rel": t, "dl": t + TT, "rem": cT}))
            k += 1
    jobs = []
    for j, (ta, it, scale, lo) in enumerate(stream):
        if ta >= horizon:
            break
        N = it.lo_N if lo else max(1, int(round(it.N * scale)))
        jobs.append({"id": j, "rel": ta, "dl": ta + D, "it": it, "N": N, "lo": lo,
                     "lpred": it.lo_pred if lo else it.lpred,
                     "fast_end": None, "esc_end": None, "state": "none", "used": 0, "allow": 0,
                     "lane": None})
        rel.append((ta, 1, {"kind": "fast", "rel": ta, "dl": ta + cfg["fast_deadline"], "job": j}))
    rel.sort(key=lambda x: (x[0], x[1]))
    # ---------------- state
    now, ri = 0.0, 0
    hard, tenantq, inline, bgq, srvq = [], [], [], [], []
    active, cs, ds = False, 0.0, -1e9
    want_since = None
    bucket = [cfg.get("bucket_depth", 2.0), 0.0]
    miss = {"brake": 0, "fast": 0}
    resp = {"brake": [], "fast": []}
    busy, maxblock = 0.0, 0.0
    cus, mode, alarms = [0.0], "nominal", []
    safe_until, safe_entries, overruns = -1.0, 0, 0
    safe_time = 0.0
    tenant_done, tenant_miss, tenant_jobs = 0.0, 0, 0

    def in_safe():
        return policy in SAFE_POLICIES and now < safe_until

    def to_bg(j):
        jobs[j]["state"] = "background"
        jobs[j]["lane"] = "bg"
        bgq.append(j)

    def trigger(j, t):
        nonlocal active, cs, ds
        jb = jobs[j]
        if policy == "fast_only" or in_safe():
            jb["state"] = "rejected"
            if trace is not None and in_safe():
                trace.append(("reject_safe", t, safe_until))
            return
        if policy == "fifo1" or policy == "edf_inline":
            jb["state"] = "queued"; jb["lane"] = "inline"; inline.append(j); return
        if policy == "mean_budget":
            tok = min(cfg.get("bucket_depth", 2.0), bucket[0] + (t - bucket[1]) * cfg["p_hat"] / cfg["T_I"])
            bucket[1] = t
            if tok >= 1.0:
                bucket[0] = tok - 1.0; jb["state"] = "queued"; jb["lane"] = "inline"; inline.append(j)
            else:
                bucket[0] = tok; jb["state"] = "rejected"
            return
        if policy in ("hfb", "hfb_safe"):
            jb["forecast"] = (jb["dl"] - mu - t) >= allow_nom * med / max(0.05, 1.0 - cfg["U_hard_med"])
            to_bg(j); return
        # server-based policies
        if policy == "dia_noadmit":
            jb["allow"] = 10 ** 6; jb["state"] = "queued"; jb["lane"] = "guar"; srvq.append(j); return
        if policy in ("dia", "dia_r", "dia_nobg", "dia_nosafe", "dia_oneshot") and mode == "degraded":
            if policy in BG_POLICIES:
                to_bg(j)
            else:
                jb["state"] = "rejected"
            return
        need = allow_wc if policy in ("idk_wc", "idk_wc_bg") else allow_nom
        if policy == "dia_oneshot":
            ok = True
        else:
            backlog = sum(jobs[q]["allow"] - jobs[q]["used"] for q in srvq)
            ok = finish_bound(t, active, cs, ds, Q, P, qbar, backlog + need) <= jb["dl"] - mu
        if ok:
            jb["allow"] = need; jb["state"] = "queued"; jb["lane"] = "guar"; srvq.append(j)
        elif policy in BG_POLICIES:
            to_bg(j)
        else:
            jb["state"] = "rejected"

    def observe(exceed):
        nonlocal mode
        if policy in ("dia", "dia_r", "dia_nobg", "dia_nosafe", "dia_oneshot", "dia_noadmit") and mode == "nominal":
            if cusum(cus, exceed, cfg["cusum_p0"], cfg["cusum_p1"], cfg["cusum_h"]):
                mode = "degraded"; alarms.append(now)

    def enter_safe():
        nonlocal safe_until, safe_entries, active
        nonlocal safe_time
        if now >= safe_until:
            safe_entries += 1
            safe_time += cfg["safe_hold"]
        else:
            safe_time += now + cfg["safe_hold"] - safe_until
        safe_until = now + cfg["safe_hold"]
        if trace is not None:
            trace.append(("safe", now, safe_until))
        for q in list(srvq) + list(bgq):
            jobs[q]["state"] = "aborted"
        srvq.clear(); bgq.clear(); active = False

    while True:
        while ri < len(rel) and rel[ri][0] <= now + 1e-12:
            _, typ, obj = rel[ri]; ri += 1
            if obj["kind"] == "tenant":
                tenantq.append(obj); tenant_jobs += 1
            else:
                hard.append(obj)
        # expire escalations at their commit instant
        for q in list(srvq):
            jb = jobs[q]
            if now >= jb["dl"] - mu:
                srvq.remove(q); jb["state"] = "aborted"
        for lst in (inline, bgq):
            for q in list(lst):
                if now >= jobs[q]["dl"] - mu:
                    lst.remove(q); jobs[q]["state"] = "aborted"
        for tj in list(tenantq):
            if now >= tj["dl"]:
                tenantq.remove(tj); tenant_miss += 1
        def bg_pick():
            def fits(q):
                return jobs[q]["dl"] - mu - now >= max(0, allow_nom - jobs[q]["used"]) * med
            started = [q for q in bgq if jobs[q]["used"] > 0 and fits(q)]
            feas = started or [q for q in bgq if fits(q)]
            return max(feas, key=lambda q: jobs[q]["dl"]) if feas else None
        # sporadic server job management (dia_r: the reservation also serves background escalations)
        if policy in SERVER_POLICIES:
            want = bool(srvq) or (policy == "dia_r" and bg_pick() is not None)
            if active and (cs < qbar or not want):
                active = False
                if trace is not None:
                    trace.append(("srv_end", now, cs, want))
            if not want:
                want_since = None
            elif not active and want_since is None:
                want_since = now
            if not active and want and now >= max(ds, want_since):
                rel_s = max(ds, want_since)          # S1: released exactly at max(previous deadline, enqueue time)
                if trace is not None:
                    trace.append(("release", now, rel_s, ds, want_since))
                active, cs, ds = True, Q, rel_s + P  # even if a non-preemptive segment delayed the dispatcher
                want_since = None
        # ---------------- choose
        cand = []
        for h in hard:
            cand.append(((h["rel"] if policy == "fifo1" else h["dl"]), 0, "hard", h))
        if policy == "fifo1":
            for q in inline:
                cand.append((jobs[q]["esc_rel"], 1, "one", q))
        elif policy in INLINE_POLICIES:
            for q in inline:
                cand.append((jobs[q]["dl"], 1, "chunk", q))
        elif policy in SERVER_POLICIES and active:
            if srvq:
                cand.append((ds, 1, "srv", srvq[0]))
            else:
                cand.append((ds, 1, "srvbg", bg_pick()))
        if not cand and tenantq:
            tj = min(tenantq, key=lambda x: x["dl"])
            cand.append((0, 2, "tenant", tj))
        if not cand and bgq:
            b = bg_pick()
            if b is not None:
                cand.append((0, 3, "bg", b))
        if not cand:
            nxt = [rel[ri][0]] if ri < len(rel) else []
            if policy in SERVER_POLICIES and (srvq or (policy == "dia_r" and bgq)) and not active:
                nxt.append(max(ds, want_since if want_since is not None else ds))
            if bgq:  # a background escalation may become infeasible only; nothing else to wait for
                pass
            nxt = [x for x in nxt if x > now + 1e-12]
            if not nxt:
                break
            now = min(nxt)
            continue
        cand.sort(key=lambda c: (c[0], c[1]))
        _, _, kind, obj = cand[0]
        f = factor(now)
        if kind == "hard":
            hard.remove(obj)
            c = (ex.brake(rng) if obj["kind"] == "brake" else ex.fast(rng)) * f
            now += c; busy += c
            resp[obj["kind"]].append(now - obj["rel"])
            if now > obj["dl"] + 1e-9:
                miss[obj["kind"]] += 1
            if c > (CB if obj["kind"] == "brake" else CF) + 1e-12:
                overruns += 1
                if policy in SAFE_POLICIES:
                    enter_safe()
            if obj["kind"] == "fast":
                jb = jobs[obj["job"]]; jb["fast_end"] = now
                if jb["it"].conf < th and now < jb["dl"] - mu:
                    jb["esc_rel"] = now; trigger(obj["job"], now)
        elif kind == "tenant":
            seg = min(obj["rem"], scen.get("tenant_seg", qbar * 0.9)) * f
            now += seg; busy += seg; tenant_done += seg
            obj["rem"] -= seg / f
            if obj["rem"] <= 1e-9:
                tenantq.remove(obj)
        elif kind == "one":
            jb = jobs[obj]; inline.remove(obj)
            c = ex.oneshot(rng) * (jb["N"] / max(1, jb["it"].N)) * f * cfactor(now)
            now += c; busy += c; maxblock = max(maxblock, c)
            jb["esc_end"] = now; jb["state"] = "done"
        else:  # chunk of inline / server / background escalation
            jb = jobs[obj]
            if policy == "dia_oneshot" and kind == "srv":
                c = ex.oneshot(rng) * (jb["N"] / max(1, jb["it"].N)) * f
                steps = jb["N"]
            else:
                c = ex.chunk(rng, jb["used"]) * f * cfactor(now)
                if p_re and rng.random() < p_re:
                    c += ex.chunk(rng, 0) * f  # re-prefill after prefix-cache eviction
                steps = 1
            if trace is not None:
                trace.append(("chunk", now, kind, obj, cs, jb["dl"] - mu))
            now += c; busy += c; maxblock = max(maxblock, c)
            if kind in ("srv", "srvbg"):
                cs -= c
            jb["used"] += steps
            if c > qbar + 1e-12:
                overruns += 1
                if policy in SAFE_POLICIES:
                    enter_safe()
                    continue
            if jb["used"] >= jb["N"]:
                jb["esc_end"] = now; jb["state"] = "done"
                (srvq if kind == "srv" else inline if kind == "chunk" else bgq).remove(obj)
                if jb["lane"] == "guar":  # D1: the drift monitor observes promised escalations only (Method 3.3)
                    observe(jb["N"] > allow_nom)
            elif kind == "srv" and jb["used"] >= jb["allow"]:
                srvq.remove(obj); jb["state"] = "aborted"
                observe(True)
    # ---------------- commit outcomes (identical contract)
    out = {"jobs": len(jobs), "useful_correct": 0, "wrong_commit": 0, "fallback": 0, "escalated": 0,
           "esc_ontime": 0, "ontime_guar": 0, "ontime_bg": 0, "correct_guar": 0, "correct_bg": 0,
           "admitted": 0, "admitted_ok_correct": 0, "large_commits": 0, "large_wrong": 0,
           "abst_useful": 0, "abst_wrong": 0, "abst_fallback": 0, "promised": 0, "promise_kept": 0, "promise_kept_correct": 0,
           "unpromised_wait": 0.0, "unpromised_n": 0, "win_adm": 0, "win_kept": 0, "win_kept_correct": 0,
           "charged_wait": 0.0, "forecast": 0, "fc_kept": 0, "fc_kept_correct": 0, "fc_charged_wait": 0.0, "nopromise_wait": 0.0,
           "promise_within_allow": 0, "promise_bound_viol": 0}
    ws = scen.get("win_start"); we = alarms[0] if alarms else None
    lat = []
    for jb in jobs:
        it, dl = jb["it"], jb["dl"] - mu
        if jb["state"] != "none":
            out["escalated"] += 1
        if jb["lane"] == "guar" and policy not in ("dia_noadmit",):
            out["admitted"] += 1
        if jb["state"] != "none" and jb.get("esc_rel") is not None:
            kept = jb["esc_end"] is not None and jb["esc_end"] <= dl
            if jb["lane"] == "guar" and policy != "dia_noadmit":
                out["promised"] += 1; out["promise_kept"] += kept; out["promise_kept_correct"] += kept and jb["lpred"] == it.label
                if ws is not None and we is not None and ws <= jb["esc_rel"] <= we:
                    out["win_adm"] += 1; out["win_kept"] += kept; out["win_kept_correct"] += kept and jb["lpred"] == it.label
            else:  # no promise at trigger: a consumer must stay conservative until the outcome is known
                out["unpromised_n"] += 1
                out["unpromised_wait"] += (jb["esc_end"] if kept else dl) - jb["esc_rel"]
            outcome_wait = (jb["esc_end"] if kept else dl) - jb["esc_rel"]
            out["nopromise_wait"] += outcome_wait          # consumer that never trusts any promise/forecast
            promised = jb["lane"] == "guar" and policy != "dia_noadmit"
            # charged metric: kept promise -> 0; broken promise -> full wait until d_j - mu; no promise -> wait until outcome
            out["charged_wait"] += (0.0 if kept else dl - jb["esc_rel"]) if promised else outcome_wait
            if promised and jb["N"] <= jb["allow"]:  # Lemma 1 / admission: such a promise must finish by d_j - mu under E1
                out["promise_within_allow"] += 1; out["promise_bound_viol"] += not kept
            if jb.get("forecast"):
                out["forecast"] += 1; out["fc_kept"] += kept; out["fc_kept_correct"] += kept and jb["lpred"] == it.label
            out["fc_charged_wait"] += ((0.0 if kept else dl - jb["esc_rel"]) if jb.get("forecast") else outcome_wait)
        src, pred = "fallback", None
        if jb["esc_end"] is not None and jb["esc_end"] <= dl:
            src, pred = "large", jb["lpred"]; lat.append(jb["esc_end"] - jb["rel"])
            out["esc_ontime"] += 1
            ok = pred == it.label
            if jb["lane"] == "guar":
                out["ontime_guar"] += 1; out["correct_guar"] += ok
                if policy != "dia_noadmit":
                    out["admitted_ok_correct"] += ok
            elif jb["lane"] == "bg":
                out["ontime_bg"] += 1; out["correct_bg"] += ok
        elif jb["fast_end"] is not None and jb["fast_end"] <= dl and it.conf >= th:
            src, pred = "fast", it.fpred; lat.append(jb["fast_end"] - jb["rel"])
        if src == "fallback":
            out["fallback"] += 1
        elif pred == it.label:
            out["useful_correct"] += 1
        else:
            out["wrong_commit"] += 1
        if src == "large":
            out["large_commits"] += 1; out["large_wrong"] += pred != it.label
        # optional large-model abstention (same schedule; commit rule only)
        lconf = (it.lo_conf if jb["lo"] else it.lconf)
        lconf = 1.0 if lconf is None else lconf
        if src == "large" and lconf < cfg["theta_large"]:
            out["abst_fallback"] += 1
        elif src == "fallback":
            out["abst_fallback"] += 1
        elif pred == it.label:
            out["abst_useful"] += 1
        else:
            out["abst_wrong"] += 1
    out.update(miss_brake=miss["brake"], miss_fast=miss["fast"], hard_miss=miss["brake"] + miss["fast"],
               hard_jobs=len(resp["brake"]) + len(resp["fast"]) + len(hard),
               util=busy / max(now, horizon), max_resp_brake=max(resp["brake"] or [0]),
               max_resp_fast=max(resp["fast"] or [0]),
               p99_resp_brake=empirical_quantile(resp["brake"], .99) if resp["brake"] else 0.0,
               p99_resp_fast=empirical_quantile(resp["fast"], .99) if resp["fast"] else 0.0,
               p95_resp_brake=empirical_quantile(resp["brake"], .95) if resp["brake"] else 0.0,
               p95_resp_fast=empirical_quantile(resp["fast"], .95) if resp["fast"] else 0.0,
               p99_decision=empirical_quantile(lat, .99) if lat else 0.0, max_chunk=maxblock,
               alarm_time=alarms[0] if alarms else None, safe_entries=safe_entries, overruns=overruns, safe_duty=min(1.0, safe_time / horizon),
               tenant_jobs=tenant_jobs, tenant_miss=tenant_miss, tenant_done=tenant_done)
    return out
