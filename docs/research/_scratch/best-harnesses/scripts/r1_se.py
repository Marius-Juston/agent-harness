"""Gain over base and its SE for Harness^2 at k=1 (#837). Inputs: mean and SD over 3 runs, copied from the LaTeX of
arXiv 2610.14224v1 Table 1 (WorkBuddy-Bench Avg.) and Table 2 (JobBench Score, LAB Partial), via
`uv run dev lit read 2610.14224v1 --source --section "Table 1"` (and "Table 2"). SE = sqrt(SD_base^2/3 + SD_h2^2/3)."""

from math import sqrt

N = 3
cells = {  # (benchmark, model, harness): ((base mean, base SD), (Harness^2 mean, SD))
    ("WorkBuddy Avg", "Gemini 3.5 Flash", "OpenCode"): ((72.4, 0.9), (77.5, 2.5)),
    ("WorkBuddy Avg", "Gemini 3.5 Flash", "Codex"): ((74.5, 1.6), (77.5, 2.0)),
    ("WorkBuddy Avg", "GLM-5", "OpenCode"): ((64.2, 1.4), (75.7, 2.2)),
    ("WorkBuddy Avg", "GLM-5", "Codex"): ((64.4, 1.2), (75.3, 1.3)),
    ("JobBench Score", "Gemini 3.5 Flash", "OpenCode"): ((31.5, 1.1), (36.0, 2.3)),
    ("JobBench Score", "Gemini 3.5 Flash", "Codex"): ((33.9, 2.6), (35.3, 3.5)),
    ("JobBench Score", "GLM-5", "OpenCode"): ((20.6, 2.0), (24.2, 0.9)),
    ("JobBench Score", "GLM-5", "Codex"): ((23.6, 2.3), (24.8, 0.2)),
    ("LAB Partial", "Gemini 3.5 Flash", "OpenCode"): ((79.9, 0.6), (81.9, 0.6)),
    ("LAB Partial", "Gemini 3.5 Flash", "Codex"): ((71.6, 1.3), (75.6, 4.5)),
    ("LAB Partial", "GLM-5", "OpenCode"): ((59.6, 2.7), (71.4, 2.9)),
    ("LAB Partial", "GLM-5", "Codex"): ((58.1, 2.3), (65.9, 2.7)),
}
under = 0
for (bench, model, h), ((b, sb), (m, sm)) in cells.items():
    d, se = m - b, sqrt(sb**2 / N + sm**2 / N)
    flag = "under 2 SE" if d / se < 2 else ("at 2.0 SE" if round(d / se, 1) == 2.0 else "")
    under += d / se < 2
    print(f"{bench:15} {model:17} {h:8} gain {d:+5.1f}  SE {se:4.2f}  ratio {d / se:5.2f}  {flag}")
print(f"cells under 2 SE: {under} of {len(cells)}")
