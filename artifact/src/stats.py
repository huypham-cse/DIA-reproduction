"""Stdlib statistics: Clopper-Pearson, order-statistic tolerance bound, bootstrap CI, exact Wilcoxon, Holm."""
import math, random, itertools
def binom_cdf(k, n, p):
    if k < 0: return 0.0
    if k >= n: return 1.0
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))
def _bisect(f, lo, hi, it=80):
    for _ in range(it):
        m = (lo + hi) / 2
        if f(m): hi = m
        else: lo = m
    return (lo + hi) / 2
def cp_lower(x, n, delta):
    """one-sided (1-delta) Clopper-Pearson lower bound for a binomial proportion"""
    if x == 0: return 0.0
    # largest p with P(X>=x | p) <= delta
    return _bisect(lambda p: 1 - binom_cdf(x - 1, n, p) > delta, 0.0, 1.0)
def cp_upper(x, n, delta):
    if x == n: return 1.0
    return _bisect(lambda p: binom_cdf(x, n, p) <= delta, 0.0, 1.0)
def tolerance_rank(n, beta, delta):
    """smallest r such that the r-th order statistic upper-bounds the beta-quantile w.p. >= 1-delta:
    P(Bin(n, beta) <= r-1) >= 1-delta.  Returns r (1-based) or None if n too small."""
    for r in range(1, n + 1):
        if binom_cdf(r - 1, n, beta) >= 1 - delta: return r
    return None
def bootstrap_ci(xs, B=2000, seed=0, level=0.95):
    rng = random.Random(seed); n = len(xs)
    ms = sorted(sum(rng.choice(xs) for _ in range(n)) / n for _ in range(B))
    a = (1 - level) / 2
    return ms[int(a * B)], ms[int((1 - a) * B) - 1]
def wilcoxon_exact(x, y):
    """two-sided exact Wilcoxon signed-rank p-value (zero differences dropped; average ranks for ties)."""
    d = [a - b for a, b in zip(x, y) if abs(a - b) > 1e-12]
    n = len(d)
    if n == 0: return 1.0
    ad = sorted(range(n), key=lambda i: abs(d[i])); ranks = [0.0] * n; i = 0
    while i < n:
        j = i
        while j + 1 < n and abs(abs(d[ad[j + 1]]) - abs(d[ad[i]])) < 1e-12: j += 1
        for k in range(i, j + 1): ranks[ad[k]] = (i + j) / 2 + 1
        i = j + 1
    wplus = sum(r for r, v in zip(ranks, d) if v > 0)
    tot = n * (n + 1) / 2; obs = min(wplus, tot - wplus)
    cnt = 0; total = 0
    for signs in itertools.product((0, 1), repeat=n):
        w = sum(r for r, s in zip(ranks, signs) if s); total += 1
        if min(w, tot - w) <= obs + 1e-9: cnt += 1
    return cnt / total
def holm(ps):
    order = sorted(range(len(ps)), key=lambda i: ps[i]); adj = [0.0] * len(ps); run = 0.0
    for rank, i in enumerate(order):
        run = max(run, min(1.0, (len(ps) - rank) * ps[i])); adj[i] = run
    return adj

def empirical_quantile(xs, p):
    """x[floor(p*(n-1)+0.5)] (zero-based), no interpolation; None if empty."""
    if not 0 <= p <= 1:
        raise ValueError("quantile probability must be in [0, 1]")
    values = sorted(xs)
    return values[int(p * (len(values) - 1) + 0.5)] if values else None
