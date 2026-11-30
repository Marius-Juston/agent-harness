"""Arithmetic behind r2-literature-mechanisms.md: differences and intervals from numbers the papers report.

Run: uv run python docs/research/_scratch/reading-due-diligence/scripts/r2_effects.py
"""

import math


def diff_se(a: float, sa: float, b: float, sb: float) -> tuple[float, float]:
    """Difference b - a and its standard error, treating the two arms' SEs as independent (conservative when the
    arms share queries, as here: a paired test would be tighter, the paper reports none)."""
    return b - a, math.hypot(sa, sb)


# Hirsch et al. 2026, Table 3 (AI-Q, 50 DeepResearch Bench queries, mean +- SE)
for name, (a, sa, b, sb) in {
    "recall, snippets": (64.5, 3.9, 69.7, 4.1),
    "precision, snippets": (87.6, 3.0, 94.1, 2.0),
    "recall, guidance": (64.5, 3.9, 69.6, 3.2),
    "precision, guidance": (87.6, 3.0, 91.0, 2.3),
}.items():
    d, se = diff_se(a, sa, b, sb)
    print(
        f"Hirsch {name}: +{d:.1f} pts, SE {se:.1f}, z {d / se:.2f}, 95% CI [{d - 1.96 * se:.1f}, {d + 1.96 * se:.1f}]"
    )

# Dual-LLM extraction (GPT-5.2 + Gemini 3 Pro), 384 fields: Table 1 counts and the reported 342 agreements
fields, both_ok, both_bad, both_partial, agree = 384, 315, 15, 28, 342
print(
    f"dual LLM: both wrong or both partial {both_bad + both_partial}/{fields} = {(both_bad + both_partial) / fields:.1%}"
)
print(f"  disagreement queue (sent to a human): {fields - agree}/{fields} = {(fields - agree) / fields:.1%}")
# both-correct fields always agree, so the agreements that are not fully correct are agree - both_ok
print(
    f"  agreeing but not fully correct (passes a concordance check): {agree - both_ok}/{agree} = "
    f"{(agree - both_ok) / agree:.1%} of agreements, {(agree - both_ok) / fields:.1%} of all fields"
)

# Study within reviews (medRxiv preprint of the Annals paper), 9,341 data items
for name, k_ai, k_h in [("any error", 0.090, 0.110), ("major error", 0.025, 0.027), ("fabricated", 0.008, 0.005)]:
    n = 9341
    se = math.sqrt(k_ai * (1 - k_ai) / n + k_h * (1 - k_h) / n)
    d = k_ai - k_h
    print(
        f"SWAR {name}: AI-assisted - human = {d * 100:+.1f} pts, 95% CI [{(d - 1.96 * se) * 100:.1f}, {(d + 1.96 * se) * 100:.1f}]"
        " (unpaired approximation; items are paired)"
    )

# Attribute First (Slobodkin et al. 2024), human eval Tables 3-4: time per verification
for name, a, b in [("MDS", 47, 22), ("LFQA", 59, 35)]:
    print(f"Attribute-first {name}: verification time {a}s -> {b}s ({(b - a) / a:+.0%})")
