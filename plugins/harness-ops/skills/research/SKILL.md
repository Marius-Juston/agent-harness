---
name: research
description: Recursive deep research in a repository run with agent-harness — decompose a question, fan out researcher subagents in rounds, chase the gaps each round reveals until saturation, then synthesize one cited house-style note, audit it adversarially, and verify every source.
when_to_use: For any broad or decision-driving question (the domain's evidence, methods, models, tools, prior art), or when the owner asks to research something "in depth".
argument-hint: "[question]"
---

# Recursive research

Each round's findings reveal gaps; rounds run until one stops changing the recommendation. Depth
beats breadth: by default 3 researchers and 2 rounds. The owner's 'wide' (in the question or the issue) sets 5
researchers and 3 rounds; an enumeration question (list every X) takes up to 8 researchers and keeps the default
rounds.

## 0. Before round 1
- If `docs/research/INDEX.md` lists a note on the topic, **extend** it; pass its path to all.
- Claim the issue and create its worktree: `git worktree add ../<repo>-worktrees/<n>-<slug> -b <n>-<slug>`.
  Its files live under `docs/research/_scratch/<slug>/`, one per sub-question; give researchers absolute paths.
- The question: $ARGUMENTS (empty: from the issue or conversation). Write it, its scope and the
  decision it serves to `_scratch/<slug>/QUESTION.md`.

## 1. A round
0. **Check discovery.** `uv run dev lit search` prints a `discovery` line first. A researcher whose line says DEGRADED
   stops and reports; re-dispatch only once `uv run dev lit status` reports OK. The worst line is `Search coverage:`.
1. **Decompose** what is still open into non-overlapping sub-questions that together cover it, one per researcher. Split by mechanism, evidence base, prior art, tools (`uv run dev reuse check`), and risks or counter-evidence.
   One researcher argues *against* the leading answer; the contrarian is one of them.
2. **Fan out** all researchers in one response (parallel background Agent calls,
   `subagent_type: harness-ops:researcher`).
   Each prompt names: the sub-question, what is already known (file paths, not pasted text), the scratch file to
   write (`docs/research/_scratch/<slug>/r<round>-<topic>.md`), and "round mode". For a numeric claim it names the
   exact values this claim needs, not a generic list, as yes/no targets: design (randomised trial), N with its
   denominator and phase (287 of 312, phase II), population (adults over 65), condition (retrieval on), effect with
   its interval (+4.1 [2.0, 6.2]), the authors' stated limitation (single site), arXiv version (v2); the researcher
   reads for them, quotes each, then writes the claim. A researcher hands back only once
   `uv run dev cite-check` passes on that file, which needs an `against:` line (query and result) per
   recommendation-driving claim.
3. **Gap pass.** Once all return, read their hand-backs, not the files. Write
   `_scratch/<slug>/gaps-r<round>.md`, headed `findings that changed the recommendation: N, new primary sources: M`,
   with: those findings, contradictions between researchers, claims resting on one weak source or tagged
   `single-source`, and questions nobody answered. Snowball the accepted papers together
   (`uv run dev lit snowball <accepted ids>`; one paper: `uv run dev lit refs <id>`, `uv run dev lit cited-by <id>`);
   new papers go to the next round.
4. **Stop or loop.** Run another round only on the gaps. Past the default rounds,
   run one more only if the last round's N > 0, and only once. Stop when that round limit is reached, on saturation
   (N is 0), or when the quota cap is near. Record the stop reason in the gaps file.

## 2. Synthesis
Spawn ONE `harness-ops:researcher` in issue mode, told to work in the issue worktree (absolute path; no `isolation`:
the worktree exists). It reads every scratch file and writes or extends `docs/research/<slug>.md` in house style. Contradictions are resolved by
evidence strength, and unresolved ones are stated as such.

## 3. Audit, then integrate
- Spawn a `harness-ops:research-auditor` on the note and its issue. On "send back", SendMessage the synthesis
  researcher the comment URL (`gh issue view <n> --comments`); it re-reads the flagged sources, then one second audit
  runs, told it is the last round, so its Blocking findings mean 'reconsider'. On 'reconsider', the researcher drops
  failed claims or relabels them BELIEVED, rewrites the Recommendation without them and lists them in the note's
  open-issues section; the lead asks the owner before integrating a changed Recommendation.
- The scratch folder stays in git as the audit trail.

## Cheap alternative
For a quick narrative answer that drives no decision, one `harness-ops:researcher` in issue mode is enough. Anthropic's
`deep-research` report needs cite-check and a house-style note first.
