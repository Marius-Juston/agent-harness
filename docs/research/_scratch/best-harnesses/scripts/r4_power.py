"""Power and interval checks for r4-measured-effects.md (#837). Stdlib only."""

from math import ceil, sqrt
from statistics import NormalDist

Z = NormalDist().inv_cdf
za, zb = Z(0.975), Z(0.80)


def newcombe_diff(x1, n1, x2, n2):
    """Newcombe hybrid score CI for p1-p2 (unpaired)."""

    def wilson(x, n):
        p = x / n
        z = za
        c = (p + z * z / (2 * n)) / (1 + z * z / n)
        h = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
        return c - h, c + h

    p1, p2 = x1 / n1, x2 / n2
    l1, u1 = wilson(x1, n1)
    l2, u2 = wilson(x2, n2)
    d = p1 - p2
    lo = d - sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2)
    hi = d + sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)
    return d, lo, hi


print("SWE-agent Lite linting ablation, 18.0% vs 15.0% of 300 (54 vs 45), unpaired:")
d, lo, hi = newcombe_diff(54, 300, 45, 300)
print(f"  diff {d * 100:.1f} pp, 95% CI [{lo * 100:.1f}, {hi * 100:.1f}]")
print("SWE-agent Lite editor ablation, 18.0% vs 10.3% of 300 (54 vs 31):")
d, lo, hi = newcombe_diff(54, 300, 31, 300)
print(f"  diff {d * 100:.1f} pp, 95% CI [{lo * 100:.1f}, {hi * 100:.1f}]")


def n_unpaired(p0, d):
    p1 = p0 + d
    pb = (p0 + p1) / 2
    return ceil((za * sqrt(2 * pb * (1 - pb)) + zb * sqrt(p0 * (1 - p0) + p1 * (1 - p1))) ** 2 / d**2)


def n_mcnemar(d, pdisc):
    return ceil((za * sqrt(pdisc) + zb * sqrt(pdisc - d * d)) ** 2 / d**2)


print("\nTasks per arm, unpaired, 80% power, alpha .05, baseline 50%:")
for d in (0.05, 0.10, 0.15, 0.30):
    print(f"  d={d * 100:.0f} pp: {n_unpaired(0.5, d)}")
print("Paired tasks (McNemar), 80% power, alpha .05, by discordant share:")
for d in (0.05, 0.10, 0.15):
    print(
        "  d=%2.0f pp: " % (d * 100)
        + ", ".join(f"disc {p:.2f} -> {n_mcnemar(d, p)}" for p in (0.10, 0.20, 0.30) if p > d)
    )

# SWE-agent Table 10: pass@1 17.94 -> pass@2 23.89 => share of instances solved in exactly one of two runs
p1, p2 = 0.1794, 0.2389
print(
    f"\nSWE-agent run-to-run flips: P(solved in exactly one of 2 runs) ~= 2*(pass@2 - pass@1) = {2 * (p2 - p1) * 100:.1f}% of instances"
)
# Kapoor Table A1 cost ratios
print(
    f"Kapoor: LATS(GPT-4) / Warming(GPT-4) cost = {134.50 / 2.45:.1f}x; Reflexion/Warming = {3.90 / 2.45:.2f}x; LDB(GPT-4)/Warming = {6.36 / 2.45:.2f}x"
)
# Huang Table 7: MAD r2 (9 responses) vs SC 9
print(f"Huang: MAD round 2 (9 responses) 83.0 vs SC@9 88.2 -> {83.0 - 88.2:+.1f} pp on 1,319 GSM8K")
# External checker cost per repaired run
for name, rate, cost in (
    ("Sonnet+CA", 0.90, 0.17),
    ("Fable alone", 0.45, 0.91),
    ("Haiku alone", 0.26, 0.18),
    ("Haiku+CA", 0.69, 0.42),
):
    print(f"  {name}: ${cost / rate:.2f} per build-checked repair")
# Kim et al. token efficiency ratios
print(f"Kim: SAS 67.7 vs Centralized 21.5 vs Hybrid 13.6 successes/1K tok -> {67.7 / 21.5:.2f}x, {67.7 / 13.6:.2f}x")
