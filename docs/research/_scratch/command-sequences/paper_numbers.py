"""Recompute the paper differences cited in command-sequences.md sections 3.4 and 4 (#558).

Cells are copied by hand from the full texts read with `uv run dev lit read` on 2026-12-01:
- AWO, arXiv 2601.22037v2: Appendix D Tables 7 (VisualWebArena) and 9 (AppWorld).
- AWM, arXiv 2409.07429v1: Tables 1 (WebArena), 3 (Mind2Web cross-task) and 9 (AWM_AS, section 5).
- SWE-agent, arXiv 2405.15793v3: Table 1 (SWE-bench Lite), Table 3 (ablations), Table 10 (6 runs).
- ASI, arXiv 2504.06821v2: Table 1 (WebArena, claude-3.5-sonnet).
The check: which of each paper's "%" are relative changes and which are absolute points?

Run: uv run python docs/research/_scratch/command-sequences/paper_numbers.py
"""

import statistics

# AWO: (task success %, total LLM calls) per (benchmark, model), base then with meta-tools.
AWO = {
    ("VisualWebArena", "GPT 5.1"): ((20.9, 9433), (21.5, 8906)),
    ("VisualWebArena", "Claude 4.5"): ((25.0, 8695), (29.2, 7807)),
    ("VisualWebArena", "GPT-OSS (Reddit)"): ((6.1, 2141), (10.9, 2548)),
    ("AppWorld", "GPT 5.1"): ((69.6, 3665), (73.2, 3229)),
    ("AppWorld", "Claude 4.5"): ((89.3, 2801), (85.7, 2588)),
    ("AppWorld", "GPT-OSS"): ((14.3, 2137), (16.1, 2226)),
}
# AWM, gpt-4: WebArena total success and steps; Mind2Web cross-task step success and task success.
WEBARENA = {"BrowserGym": (23.5, None), "BrowserGym ax-tree": (15.0, 7.9), "AWM": (35.5, 5.9)}
MIND2WEB = {"MindAct (gpt-4)": (36.2, 2.0), "AWM offline (gpt-4)": (45.1, 4.8), "AWM_AS": (46.4, 3.6)}
# SWE-agent, GPT-4 Turbo, SWE-bench Lite (300 tasks): % resolved.
SWE = {"Shell-only": 11.00, "SWE-agent": 18.00, "No search": 15.7, "Iterative search": 12.0}
# ASI Table 1, claude-3.5-sonnet: (success %, steps).
ASI = {"Vanilla": (32.7, 5.6), "AWM": (36.3, 5.9), "ASI": (40.4, 5.0)}
SWE_RUNS = [17.33, 18.00, 18.00, 18.67, 17.33, 18.33]


def rel(new: float, old: float) -> float:
    return 100 * (new - old) / old


def main() -> None:
    print("AWO: LLM calls change (relative %), task success change (points)")
    for (bench, model), ((s0, c0), (s1, c1)) in AWO.items():
        print(f"  {bench:15} {model:17} calls {rel(c1, c0):+6.2f} %   success {s1 - s0:+.1f} points")
    print("AWM WebArena:")
    awm, bg, ax = WEBARENA["AWM"], WEBARENA["BrowserGym"], WEBARENA["BrowserGym ax-tree"]
    print(f"  vs BrowserGym: {awm[0] - bg[0]:+.1f} points, {rel(awm[0], bg[0]):+.1f} % relative")
    print(
        f"  vs ax-tree:    {awm[0] - ax[0]:+.1f} points, {rel(awm[0], ax[0]):+.1f} % relative; steps {awm[1]} vs {ax[1]}"
    )
    print("AWM Mind2Web cross-task (gpt-4):")
    base = MIND2WEB["MindAct (gpt-4)"]
    for name in ("AWM offline (gpt-4)", "AWM_AS"):
        step, task = MIND2WEB[name]
        print(
            f"  {name:20} step SR {rel(step, base[0]):+.1f} % relative ({step - base[0]:+.1f} points); task SR {base[1]} -> {task}"
        )
    print("SWE-agent, SWE-bench Lite:")
    print(
        f"  SWE-agent vs shell-only: {rel(SWE['SWE-agent'], SWE['Shell-only']):+.1f} % relative, {SWE['SWE-agent'] - SWE['Shell-only']:+.1f} points"
    )
    for name in ("No search", "Iterative search"):
        print(
            f"  {name:17} {SWE[name] - SWE['SWE-agent']:+.1f} points ({(SWE[name] - SWE['SWE-agent']) * 3:+.0f} of 300 tasks)"
        )
    print(
        f"  6 runs of the default: mean {statistics.mean(SWE_RUNS):.2f}, sd {statistics.stdev(SWE_RUNS):.2f}, range {min(SWE_RUNS)}-{max(SWE_RUNS)}"
    )
    print("ASI WebArena (claude-3.5-sonnet):")
    asi, awm_c = ASI["ASI"], ASI["AWM"]
    print(
        f"  ASI vs AWM: {asi[0] - awm_c[0]:+.1f} points, {rel(asi[0], awm_c[0]):+.1f} % relative; steps {rel(asi[1], awm_c[1]):+.1f} %"
    )


if __name__ == "__main__":
    main()
