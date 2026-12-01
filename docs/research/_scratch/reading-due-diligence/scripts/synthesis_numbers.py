"""Synthesis arithmetic for reading-due-diligence.md (#708).

Recomputes the Wilson 95 % intervals the note quotes from the round counts, and sizes the planted-error rerun that
the Recommendation's item 2 sets as its DONE WHEN (two notes, 9 plants each, pooled N = 18).

Run: uv run python docs/research/_scratch/reading-due-diligence/scripts/synthesis_numbers.py
"""

from __future__ import annotations

import math


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval for k successes in n trials."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, mid - half), min(1.0, mid + half))


def show(label: str, k: int, n: int) -> None:
    lo, hi = wilson(k, n)
    print(f"{label}: {k}/{n} = {100 * k / n:.0f} % [{100 * lo:.0f}, {100 * hi:.0f}]")


def main() -> None:
    print("## counts from the rounds")
    show("r1 newly cited papers with an in-run full-text read", 61, 256)
    show("r1 full-text reads without the 4 WebFetch-only papers", 57, 256)
    show("r1 upper bound (id-less full reads credited)", 120, 256)
    show("r1 this repository only", 2, 36)
    show("r1 auditor runs with no section-level read", 28, 35)
    show("r1 sampled merged claims not fully supported", 4, 15)
    show("r1 the same, with the arguable grep case counted supported", 3, 15)
    show("r1 supported claims that omit a limitation or effect", 5, 11)
    show("r1 merged paper claims with a quote found in full text", 7, 135)
    show("G1 merged paper claims passing every --all rule", 4, 135)
    show("G1 replayed claims with no served read of their paper", 166, 186)
    show("G2 planted errors caught (any tag)", 7, 9)
    show("G2 planted errors caught at Blocking", 5, 9)
    show("G2 planted errors needing a body section, caught", 2, 4)
    show("G2 controls with a primary false alarm", 0, 12)

    print("\n## pooled rerun on two notes (18 plants, 24 controls)")
    for k in range(12, 19):
        lo, hi = wilson(k, 18)
        print(f"  {k}/18 Blocking catches -> {100 * k / 18:.0f} % [{100 * lo:.0f}, {100 * hi:.0f}]")
    for m in range(4):
        lo, hi = wilson(m, 24)
        print(f"  {m}/24 primary false alarms -> {100 * m / 24:.0f} % [{100 * lo:.0f}, {100 * hi:.0f}]")
    # The smallest pooled k whose lower bound clears the 5/9 baseline's point estimate (56 %).
    base = 5 / 9
    k_min = next(k for k in range(19) if wilson(k, 18)[0] > base)
    print(f"  smallest k/18 whose Wilson lower bound exceeds the 5/9 Blocking baseline ({100 * base:.0f} %): {k_min}")

    print("\n## cost per run of the pilot auditor (G2 run B)")
    calls, turns, out_tok, secs = 39, 36, 26_108, 6 * 60 + 24
    print(f"  {calls} tool calls, {turns} API turns, {out_tok} output tokens, {secs} s for 21 scored claims")
    print(f"  {calls / 21:.1f} tool calls and {secs / 21:.0f} s per scored claim")

    print("\n## #726 rerun (runs C and D, auditor after #742; counts from the hand-backs scored against the keys)")
    show("C (pilot 1) caught, any tag", 9, 9)
    show("C strict (the reason is the planted error)", 8, 9)
    show("C caught at Blocking", 8, 9)
    show("D (pilot 2) caught at Blocking (all strict)", 9, 9)
    show("pooled caught at Blocking", 17, 18)
    show("pooled strict", 17, 18)
    show("pooled body-only plants caught at Blocking", 9, 10)
    show("pooled primary false alarms on controls", 0, 24)
    show("pooled secondary false alarms on controls", 1, 24)
    show("controls held after a body-section read", 6, 24)
    blocking, false_alarms = 17, 0
    met = blocking >= k_min and false_alarms <= 2
    print(f"  bar: pooled Blocking >= {k_min} of 18 and <= 2 of >= 24 controls; met: {met}")

    # The inputs below are hand-scored counts (BELIEVED, one rater); only the arithmetic is VERIFIED.
    print("\n## #728 card pilot (card auditors C and D; counts from the hand-backs scored against the keys)")
    print("  pilot-2 card audit is void under r2-audit-pilot.md 4.1 and was not rerun: pilot 1 alone is valid")
    show("pilot 1 (valid) caught at Blocking", 9, 9)
    show("pilot 1 (valid) primary false alarms on controls (Ma)", 1, 12)
    print(f"  pilot 1 auditor tool calls 37 vs 68 without cards: {1 - 37 / 68:.0%} fewer")
    est = [58 * c + 0.94 + 1.19 + 2.00 + 1.97 for c in (0.02, 0.07)]
    print(
        f"  card arm at the 4.4 estimate of $0.02-0.07 a card: ${est[0]:.2f}-{est[1]:.2f}, "
        f"{est[0] / 4.61:.1f}-{est[1] / 4.61:.1f}x the cardless $4.61; writer's $0.45 is "
        f"{0.45 / 0.07:.0f}-{0.45 / 0.02:.1f}x the estimate"
    )
    print("  the rows below pool the void pilot-2 run and are reported only")
    show("card C caught at Blocking (all strict)", 9, 9)
    show("card D caught at Blocking (all 9 strict; the ninth tagged Nit)", 8, 9)
    show("pooled caught at Blocking", 17, 18)
    show("pooled primary false alarms on controls (Ma, Decan)", 2, 24)
    show("pooled secondary false alarms on controls", 10, 24)
    show("check B: plants flagged at all", 9, 18)
    show("check B: plants flagged on the planted number (3; 4 with vec2text's population)", 4, 18)
    show("check B: controls flagged", 11, 24)
    show("check B: flagged scored claims that are plants (precision, claim level)", 9, 20)
    show("blind reader: plants whose cited field's discordance carries the planted value", 2, 18)
    calls_cards, calls_rerun = 37 + 40, 68 + 59
    print(
        f"  auditor tool calls {calls_cards} vs {calls_rerun} without cards: {1 - calls_cards / calls_rerun:.0%} fewer; bar <= 88"
    )
    usd = {"card writer": 26.16, "blind readers": 0.94 + 1.19, "card auditors": 2.00 + 1.97}
    total = sum(usd.values())
    print(
        f"  card arm $ at list prices: {usd} = {total:.2f}; without cards (#726 C+D) {2.06 + 2.55:.2f}; "
        f"ratio {total / (2.06 + 2.55):.1f}x; writer per card (58 cards) {26.16 / 58:.2f}"
    )
    print(
        "  #728 bar (>= 17 of 18 at Blocking, <= 2 primary false alarms, <= 88 auditor calls over two notes): not shown;"
    )
    print("  it would hold (17, 2, 77) only if the void pilot-2 run were scored")


if __name__ == "__main__":
    main()
