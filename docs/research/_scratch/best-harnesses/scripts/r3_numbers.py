"""Arithmetic checks for r3-research-agents.md (#837). Inputs are quoted table values."""

import math


def wilson(k, n, z=1.96):
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return round(100 * (c - h)), round(100 * (c + h))


print("harness 17/18 Wilson:", wilson(17, 18), " 0/24:", wilson(0, 24))
# PaperQA2 (2409.13740v2 §2): accuracy = precision * answered share
print("PaperQA2 precision*(1-abstain):", round(85.2 * (1 - 0.219), 1), "vs reported 66.0")
# WikiCrow (§4): precision = supported / cited
for name, unsup, uncited, rep in [("WikiCrow", 13.5, 3.5, 86.1), ("Wikipedia", 24.9, 13.6, 71.2)]:
    sup = 100 - unsup - uncited
    print(name, "precision recomputed:", round(100 * sup / (sup + unsup), 1), "reported", rep)
# ContraCrow (§5): validated contradictions per paper
print("ContraCrow 2.34*0.70 =", round(2.34 * 0.70, 2), "(reported 1.64)")
# Hirsch et al. 2608.24306 Table 3 (mean +- SE), independent-arms z
base = {"recall": (64.5, 3.9), "precision": (87.6, 3.0)}
for arm, vals in {
    "snippets": {"recall": (69.7, 4.1), "precision": (94.1, 2.0)},
    "guidance": {"recall": (69.6, 3.2), "precision": (91.0, 2.3)},
}.items():
    for m, (v, se) in vals.items():
        b, bse = base[m]
        d = v - b
        s = math.sqrt(se**2 + bse**2)
        print(f"AI-Q {arm} {m}: +{d:.1f}, SE {s:.2f}, z {d / s:.2f}")
# OpenScholar 2411.14199v1 Fig 4a (LaTeX): (Corr, Cite)
abl = {
    "OS-8B": {
        "full": (51.3, 47.9),
        "-training": (49.4, 42.3),
        "-reranking": (49.6, 28.2),
        "-feedback": (51.1, 50.2),
        "-attribution": (49.3, 44.0),
    },
    "OS-GPT4o": {
        "full": (57.7, 39.5),
        "-reranking": (52.4, 22.9),
        "-feedback": (55.1, 31.0),
        "-attribution": (55.6, 30.6),
    },
}
for model, rows in abl.items():
    fc, fi = rows["full"]
    for k, (c, i) in rows.items():
        if k != "full":
            print(f"OpenScholar {model} {k}: Corr {c - fc:+.1f}, Cite {i - fi:+.1f}")
# BibAgent 2601.16993v2 Table 1 (Full-Text, BibAgent)
t1 = {
    "gpt-5": (92.1, 98.8),
    "o4-mini": (88.4, 96.4),
    "gpt-4o": (84.6, 94.8),
    "gpt-oss-120b": (82.9, 92.7),
    "gpt-oss-20b": (72.4, 87.6),
    "claude-sonnet-4": (91.3, 97.8),
    "claude-opus-4": (94.3, 100.0),
    "gemini-2.5-pro": (95.8, 97.9),
    "gemini-3-flash": (93.1, 96.4),
    "gemini-3-pro": (96.8, 100.0),
    "nemotron-3-nano": (73.0, 88.4),
    "nemotron-super-49b": (80.8, 89.9),
    "qwen3-235b": (86.4, 95.5),
    "qwen3-vl-32b": (79.3, 92.4),
    "qwen3-vl-8b": (54.8, 80.2),
    "ministral-3-14b": (56.2, 82.1),
    "magistral-medium": (66.4, 87.0),
    "deepseek-v3.2": (88.0, 98.6),
    "deepseek-r1": (92.4, 97.2),
    "r1-distill-32b": (76.6, 92.0),
    "r1-distill-14b": (68.4, 88.1),
    "llama-3.1-405b": (74.5, 91.0),
    "llama-3.3-70b": (70.3, 84.6),
}
g = {k: round(b - a, 1) for k, (a, b) in t1.items()}
print("BibAgent gains: min", min(g.items(), key=lambda x: x[1]), "max", max(g.items(), key=lambda x: x[1]), "n", len(g))
print("BibAgent gains > 19.8:", {k: v for k, v in g.items() if v > 19.8})
