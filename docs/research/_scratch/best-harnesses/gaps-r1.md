findings that changed the recommendation: 6, new primary sources: 17

# Gaps after round 1 (#837)

Read from the four hand-backs (r1-harness2.md, r2-leading-harnesses.md, r3-research-agents.md, r4-measured-effects.md).

## Findings that changed the recommendation
1. google-research/harness2 is a harness optimizer (propose-probe-merge over another agent's file-based setup), not a peer harness; one step costs ~6-8x base tokens (30-40x at k=5), 3-4 of its 12 one-step gains are within 2 SE, and held-out transfer of harness evolution is +0.0 pp (r1, r4). Do not adopt the loop; adopt small parts (evidence-tagged lessons, eval-trial env scrubbing, eval caching by fingerprint).
2. Among peers only gstack publishes controlled with/without evals (vendor-run): a replayed-command guard eval (98.1 % destructive caught, 0.39 % benign asked), skills unopened in 363 trials without naming, a test-after-edit Stop hook with no effect (r2). This harness has no no-plugin or placebo arm in dev eval.
3. This harness's guard: 195 refusals in 26,767 Bash calls (0.73 %); 41 % are `git worktree remove --force`, 10 are hook timeouts that block under onFailure: block (r2, VERIFIED). Friction with a measurable false-refusal share.
4. Research agents build reading into the pipeline (PaperQA2 RCS, ScholarQA quote extraction) but verify more weakly than cite-check; passage retrieval before judging (BibAgent) gains +2.1 to +25.9 with fewer tokens on synthetic errors (r3).
5. Measured nulls/harms: multi-agent on sequential coding, debate, self-review without an external signal, self-evolving harnesses, off-the-shelf memory, generic and self-written skills, LLM-written context files; measured helps: model-fitted interfaces, context management under tight windows, task-specific skills, parallel attempts, located external checkers (r4).
6. Adoption bar (r4): beat a simple same-compute baseline, report cost with success, paired tasks with an interval excluding zero (~155-234 tasks for 10 pp at ~12 % run-to-run disagreement), held-out, same model strength, non-vendor, and any review/memory loop needs an external signal.

## Contradictions
- r2 (gstack: guard catches 98.1 %) vs r2's own caveat (98 % of the destructive set is Terminal-Bench containers): the guard number does not transfer to repository work.
- r4 (multi-agent harms sequential coding) vs this harness's structure: our sub-agents work on separate issues with external signals (gate, reviewer findings located by line), not as debaters on one task — the measured harm is about the latter; no study tests the former.

## Unanswered (become build issues, not a round 2)
- Can an eval trial use GH_TOKEN (devkit/evals.py:135-137)? A security check.
- False-refusal rate of guard_bash on a labelled sample, and a replay of real commands.
- Does the plugin beat a no-plugin and a placebo arm on dev eval scenarios at equal compute?
- Does passage retrieval before judging raise the auditor's catch rate on the #726 pilot notes?

## Stop
Stopped after round 1: every open question is a measurement of this harness, which belongs in a build issue's DONE WHEN, not in a literature round.
