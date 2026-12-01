"""Recompute the PaSa and SPAR differences cited in lit-search-quality.md section 8 (#564).

Cells are copied by hand from arXiv 2501.10120v2 (PaSa) Tables 5 and 7 and arXiv 2507.15245v1 (SPAR)
Tables 1 and 5, as read through the arxiv MCP on 2026-12-01. The check: are the papers' "%" differences
absolute recall points (new - old) or relative changes ((new - old) / old)?

Run: uv run python docs/research/_scratch/quote-backfill/pasa_numbers.py
"""

# PaSa Table 7 (ablation): (crawler recall, precision, recall) per dataset.
T7 = {
    "AutoScholarQuery": {"w/o Expand": (0.3355, 0.1445, 0.2536), "PaSa-7b": (0.7931, 0.1448, 0.4834)},
    "RealScholarQuery": {"w/o Expand": (0.3359, 0.6738, 0.2890), "PaSa-7b": (0.7071, 0.5146, 0.6111)},
}
# PaSa Table 5 (RealScholarQuery): recall@20, recall@50, recall@100.
T5 = {"Google with GPT-4o": (0.2020, 0.2573, 0.2946), "PaSa-7b": (0.5798, 0.6563, 0.6929)}
# SPAR Table 5 (RefChain ablation): recall after the relevance filter, without and with RefChain.
SPAR_T5 = {"AutoScholar": (0.41, 0.44), "SPARBench": (0.13, 0.15)}
# SPAR Table 5: raw recall, over every retrieved document before the filter, without and with RefChain.
SPAR_T5_RAW = {"AutoScholar": (0.58, 0.77), "SPARBench": (0.26, 0.31)}
# SPAR Table 1 (SPARBench recall): PaSa as run by SPAR's authors, and Google restricted to arXiv.
SPAR_T1 = {"PaSa": 0.1009, "Google-ArXiv": 0.2800, "SPAR": 0.3103}


def main() -> None:
    for ds, rows in T7.items():
        full, ablated = rows["PaSa-7b"], rows["w/o Expand"]
        for i, name in enumerate(("crawler recall", "precision", "recall")):
            diff = full[i] - ablated[i]
            print(
                f"PaSa T7 {ds} {name}: {ablated[i]:.4f} -> {full[i]:.4f}, "
                f"{100 * diff:+.2f} points, {100 * diff / ablated[i]:+.1f}% relative"
            )
    for k, name in enumerate(("recall@20", "recall@50", "recall@100")):
        g, p = T5["Google with GPT-4o"][k], T5["PaSa-7b"][k]
        print(
            f"PaSa T5 RealScholarQuery {name}: Google+GPT-4o {g:.4f}, PaSa-7b {p:.4f}, "
            f"{100 * (p - g):+.2f} points, {p / g:.2f}x"
        )
    for ds, (without, with_) in SPAR_T5.items():
        print(
            f"SPAR T5 {ds} RefChain recall: {without:.2f} -> {with_:.2f}, "
            f"{100 * (with_ - without):+.0f} points, {100 * (with_ - without) / without:+.2f}% relative"
        )
    for ds, (without, with_) in SPAR_T5_RAW.items():
        print(f"SPAR T5 {ds} RefChain raw recall: {without:.2f} -> {with_:.2f}, {100 * (with_ - without):+.0f} points")
    final = [100 * (b - a) for a, b in SPAR_T5.values()]
    final += [100 * (r["PaSa-7b"][2] - r["w/o Expand"][2]) for r in T7.values()]
    candidate = [100 * (b - a) for a, b in SPAR_T5_RAW.values()]
    candidate += [100 * (r["PaSa-7b"][0] - r["w/o Expand"][0]) for r in T7.values()]
    print(f"range, recall after each system's filter: {min(final):+.0f} to {max(final):+.0f} points")
    print(
        f"range, candidate recall before it (PaSa crawler, SPAR raw): {min(candidate):+.0f} to {max(candidate):+.0f} points"
    )
    print(f"SPAR T1 SPARBench recall (copied cells, nothing computed): {SPAR_T1}")


if __name__ == "__main__":
    main()
