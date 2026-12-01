"""Recompute the derived numbers #732 adds to four notes from the tables the papers print (transcribed below from
`uv run dev lit read <id> --section ...` or the authors' PDFs on 2026-12-01). Pure arithmetic, no network.

Run: uv run python docs/research/_scratch/quote-backfill-732/scripts/numbers.py
"""

# Sen et al. 2026, "Is Grep All You Need?", arXiv 2605.15184v1, Table 1 (§4.1.3): accuracy % on 116 LongMemEval-S
# questions, (grep inline, vector inline, grep programmatic, vector programmatic) per (model, harness).
GREP_TABLE1 = {
    ("Claude Opus 4.6", "Chronos"): (93.1, 83.6, 80.2, 81.9),
    ("Claude Opus 4.6", "Claude Code"): (76.7, 75.0, 68.1, 79.3),
    ("Claude Haiku 4.5", "Chronos"): (83.6, 76.7, 83.6, 81.9),
    ("Claude Haiku 4.5", "Claude Code"): (55.2, 44.0, 37.1, 32.8),
    ("GPT-5.4", "Chronos"): (89.7, 81.9, 87.1, 75.0),
    ("GPT-5.4", "Codex CLI"): (93.1, 75.9, 55.2, 67.2),
    ("Gemini 3.1 Pro", "Chronos"): (91.4, 82.8, 79.3, 76.7),
    ("Gemini 3.1 Pro", "Gemini CLI"): (81.9, 75.0, 81.0, 82.8),
    ("Gemini 3.1 Flash-Lite", "Chronos"): (86.2, 62.9, 85.3, 72.4),
    ("Gemini 3.1 Flash-Lite", "Gemini CLI"): (87.1, 67.2, 68.1, 74.1),
}

# Juloori et al. 2025, "CI at Scale", arXiv 2501.03440v2, §X-A..X-C: per-monorepo % reductions after the rollout.
UBER = {
    "builds-to-changes ratio": {"Go": 45.45, "iOS": 47.86, "Android": 64.02},
    "CPU hours": {"Go": 44.70, "iOS": 34.86, "Android": 52.23},
    "P95 waiting time": {"Go": 44.67, "iOS": 33.32, "Android": 31.66},
}
UBER_CPU_HOURS = {"Go": (1485, 821), "iOS": (472, 307), "Android": (729, 348)}  # weekly mean before, after (§X-B)

# Tornhill and Borg 2022, "Code Red", arXiv 2203.04374v1: Table 2 (§5.1) Jira defects per file and Table 3 (§5.2)
# mean Time-in-Development (minutes), (Healthy, Warning, Alert).
CODE_RED_DEFECTS = (0.25, 0.94, 3.70)
CODE_RED_TID = (7815.6, 13934.6, 17544.5)

# Caumartin et al. 2026, arXiv 2607.11046v1, Table 2 (§4.2): representation footprints in MTok, (ROLESUM, RAW).
FOOTPRINT = {"LCA": (9.9, 102.9), "SWE": (39.7, 830.0)}

# Kauhanen et al. 2021 (SANER), Tables I and II (§VI): file-granularity missed fault rate %, raw and adjusted, and
# Table I's file-granularity test set size (% of the suite) and suite size (tests).
KAUHANEN = {"Flask": (2.43, 2.09), "Rich": (0.00, 0.00), "Python-rsa": (2.25, 1.60)}
KAUHANEN_FILE_SET = {"Flask": (32.46, 487), "Rich": (14.13, 391), "Python-rsa": (26.00, 94)}

# Bhola et al. 2026, "Code Isn't Memory", arXiv 2606.22417v1, Table IV (§6.1): $/solved (SC-ON, SC-OFF, OpenCode).
DOLLARS_PER_SOLVE = (2.30, 2.84, 2.92)


def main() -> None:
    inline = sum(g > v for g, v, _, _ in GREP_TABLE1.values())
    prog = [k for k, (_, _, gp, vp) in GREP_TABLE1.items() if vp > gp]
    print(f"grep: inline grep > inline vector in {inline}/{len(GREP_TABLE1)} pairs")
    print(f"grep: programmatic vector > programmatic grep in {len(prog)}/{len(GREP_TABLE1)}: {prog}")
    for metric, per in UBER.items():
        print(f"uber: {metric} unweighted mean of 3 repos = {sum(per.values()) / 3:.1f}%")
    before = sum(b for b, _ in UBER_CPU_HOURS.values())
    after = sum(a for _, a in UBER_CPU_HOURS.values())
    print(f"uber: CPU hours pooled {before} -> {after} = -{100 * (1 - after / before):.1f}%")
    h, _, a = CODE_RED_DEFECTS
    print(f"code red: Alert/Healthy defects per file = {a / h:.1f}x")
    h, w, a = CODE_RED_TID
    print(
        f"code red: Time-in-Development Alert +{100 * (a / h - 1):.0f}%, Warning +{100 * (w / h - 1):.0f}% vs Healthy"
    )
    for ds, (role, raw) in FOOTPRINT.items():
        print(f"representations: {ds} raw source / role summaries = {raw / role:.1f}x")
    for p, (raw, adj) in KAUHANEN.items():
        print(f"rts python: {p} file-level missed faults {raw}% raw, {adj}% adjusted")
    sizes = [s for s, _ in KAUHANEN_FILE_SET.values()]
    tests = [n for _, n in KAUHANEN_FILE_SET.values()]
    print(
        f"rts python: file-level selection ran {min(sizes)}-{max(sizes)}% of suites of {min(tests)}-{max(tests)} tests"
    )
    print(f"rts python: max raw file-level missed faults {max(r for r, _ in KAUHANEN.values())}%")
    on, off, oc = DOLLARS_PER_SOLVE
    print(f"index: $/solved SC-ON vs OpenCode -{100 * (1 - on / oc):.0f}%, vs SC-OFF -{100 * (1 - on / off):.0f}%")


if __name__ == "__main__":
    main()
