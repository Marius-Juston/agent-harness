"""Arithmetic behind reading-due-diligence.md §3.6 (#740): TICK/STICK (arXiv 2410.03608v1) table cells.

Every input is a cell read from the paper's LaTeX source (Tables 1, 4, 5) via `uv run dev lit read 2410.03608 --source`.
Run: uv run python docs/research/_scratch/reading-due-diligence/scripts/tick_numbers.py
"""

import math

# Table 4: pairwise agreement with humans on Internal, GPT-4o judge, PLD-0 = exact agreement.
direct, check_then_score, tick = 0.464, 0.487, 0.522
gain = tick - direct
listed_only = check_then_score - direct
print(f"TICK - direct scoring: {gain * 100:.1f} points exact agreement")
print(
    f"checklist in the prompt but not answered item by item (check-then-score): {listed_only * 100:.1f} points, "
    f"{listed_only / gain:.0%} of TICK's gain"
)

# The paper reports no interval; its WPLD definition takes N as the number of instructions (up to 612 on Internal). Smallest N per arm at which a 5.8-point difference
# clears 1.96 standard errors if the two arms were independent samples (a paired test, which the design allows,
# would need fewer).
var = direct * (1 - direct) + tick * (1 - tick)
n_needed = 1.96**2 * var / gain**2
print(f"unpaired N per arm for |z| >= 1.96 at this difference: {math.ceil(n_needed)}")

# Table 1: one step of self-refinement on LiveBench (Base, Self-Refine, STICK).
livebench = {
    "Command-R+": {
        "Overall": (32.0, 23.7, 35.8),
        "Reasoning": (29.2, 30.0, 37.0),
        "Instructions": (69.6, 60.5, 75.8),
        "Language": (24.6, 13.8, 24.1),
    },
    "GPT-4o": {
        "Overall": (55.4, 47.1, 56.2),
        "Reasoning": (53.3, 52.7, 53.3),
        "Instructions": (73.3, 62.8, 76.2),
        "Language": (50.9, 51.4, 50.4),
    },
}
for model, rows in livebench.items():
    for task, (base, refine, stick) in rows.items():
        print(f"{model:10s} {task:12s} STICK {stick - base:+.1f}  Self-Refine {refine - base:+.1f}")

# Table 5: best-of-8 with Command-R+ (InFoBench DRFR, WildBench WB-Score).
print(f"best-of-8 InFoBench STICK - greedy: {(0.894 - 0.843) * 100:+.1f} points DRFR")
print(f"best-of-8 WildBench STICK - greedy: {71.2 - 64.9:+.1f} WB-Score")
