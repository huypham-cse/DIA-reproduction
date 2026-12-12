"""Theorem-1 test (revision 2): limited-preemptive EDF processor-demand test for the hard tasks plus the
sporadic EDF server tau_S = (Q, P, P), whose jobs consist of non-preemptive chunks <= qbar.
Background-lane chunks and soft-tenant segments are non-preemptive sections <= qbar with deadline +inf."""
import math


def dbf(C, T, D, L):
    return 0.0 if L < D else (math.floor((L - D) / T) + 1) * C


def hard_test(tasks, Q, P, qbar, Lmax=None):
    """tasks: list of (C, T, D) hard sporadic tasks with arbitrary relative deadlines (D may exceed T), each job one NP segment of length <= C.
    Server: sporadic task (Q, P, P), NP regions <= qbar (requires Q >= qbar).
    Condition (Thm 1): for every absolute check point L in {D_i + k T_i} U {P + k P} up to L*:
        B(L) + sum_i dbf_i(L) + dbf_S(L) <= L,
    B(L) = max(qbar, max{C_i : D_i > L})  (qbar covers background/tenant/server chunks).
    Returns (ok, min slack, rows)."""
    if Q < qbar:
        return False, None, []
    allt = list(tasks) + [(Q, P, P)]
    U = sum(C / T for C, T, D in allt)
    if U >= 1:
        return False, None, []
    Bmax = max([qbar] + [C for C, T, D in tasks])
    Lstar = max(max(D for _, _, D in allt), (Bmax + sum(max(0.0, (T - D)) * C / T for C, T, D in allt)) / (1 - U))
    Lmax = Lmax or Lstar
    pts = sorted({D + k * T for C, T, D in allt for k in range(int(Lmax / T) + 2) if D + k * T <= Lmax + 1e-9})
    worst, rows = float("inf"), []
    for L in pts:
        B = max([qbar] + [C for C, T, D in tasks if D > L])
        lhs = B + sum(dbf(C, T, D, L) for C, T, D in allt)
        rows.append((L, lhs)); worst = min(worst, L - lhs)
    return worst >= -1e-12, worst, rows


def hard_test_noserver(tasks, qbar, Lmax=None):
    """Theorem 1 applied to H alone (no server): background chunks and tenant segments only block (<= qbar)."""
    U = sum(C / T for C, T, D in tasks)
    if U >= 1:
        return False, None, []
    Bmax = max([qbar] + [C for C, T, D in tasks])
    Lstar = max(max(D for _, _, D in tasks), (Bmax + sum(max(0.0, (T - D)) * C / T for C, T, D in tasks)) / (1 - U))
    Lmax = Lmax or Lstar
    pts = sorted({D + k * T for C, T, D in tasks for k in range(int(Lmax / T) + 2) if D + k * T <= Lmax + 1e-9})
    worst, rows = float("inf"), []
    for L in pts:
        B = max([qbar] + [C for C, T, D in tasks if D > L])
        lhs = B + sum(dbf(C, T, D, L) for C, T, D in tasks)
        rows.append((L, lhs)); worst = min(worst, L - lhs)
    return worst >= -1e-12, worst, rows
