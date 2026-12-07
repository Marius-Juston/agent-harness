"""Arithmetic behind §11 of test-suite-design.md (#939): the keep/revert rule for the builder's mutants step.

Inputs are the 2026-12-07 effectiveness audit's counts as recorded in #939. Exact binomial tails, no sampling."""

from math import comb

N, KEEP_AT_MOST = 30, 13  # the next 30 reviewer-reviewed PRs; keep the step if at most 13 are sent back in round 1
base = 58 / 107  # round-1 send-back rate over 107 reviewed merged PRs
avoidable = (17 + 7) / 107  # PRs with an edge-input Blocking line, plus about 7 with a mutants survivor (may overlap)


def at_most(k: int, n: int, p: float) -> float:
    return sum(comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k + 1))


print(f"baseline {base:.3f}, keep threshold {KEEP_AT_MOST}/{N} = {KEEP_AT_MOST / N:.3f}")
print(f"P(keep | no effect, p={base:.3f}) = {at_most(KEEP_AT_MOST, N, base):.3f}")
for p in (base - avoidable, base - avoidable / 2, 0.36):
    print(f"P(keep | p={p:.3f}) = {at_most(KEEP_AT_MOST, N, p):.3f}")
