findings that changed the recommendation: 5, new primary sources: 14

# Gaps after round 2 (#708)

Read from the three hand-backs (r2-proof-of-reading.md, r2-extraction-cards.md, r2-audit-pilot.md).

## Findings that changed the recommendation
1. The gate's coverage, not its rule, is the first fix (G1). cite-check parses 135 claims of 309 paper links; two parser
   bugs (a `; SOURCED` split losing 7 links; `kind()` blind when the link precedes the claim text, 14 claims, numeric
   claims passing on the abstract) and 80 unlabelled body citations (66 next to numbers). Only 4 of 135 claims pass
   every rule today. Backfill costs about 280 k tokens of tool output.
2. Read receipts would have flagged 0 of r1's 4 failing merged claims (G1): they are capture-cheap (a PostToolUse hook,
   ~0.01 s, no context) but their unique value is narrow (quotes on papers dev lit cannot fetch; proof a whole section
   was read). They go last, as a note, promoted only on a measured false-refusal rate.
3. The auditor as it is (post-#710) caught 7/9 planted errors (78 % [45, 94]), all strict, 0/12 false alarms [0, 24 %];
   but only 5/9 at Blocking (two wrong-N tagged Nit), and errors that need a body section were caught 2/4 vs 5/5 in the
   abstract. Both misses were coverage (a paper never fetched; one section read), not judgement (G2). Decision rule's
   first branch: force the re-read rather than add review layers; make a wrong number, N or population Blocking.
4. Extraction errors are mostly omissions (87.8 % of LLM errors missing fields; fabrication < 1 %); numeric and
   outcome fields are worst; what helps is field-specific prompting (+14.8 recall), a blind second extraction, and
   open questions over yes/no (G3). A card's deterministic checks caught 2 of r1's 4 failures (wrong N, superseded
   version) with 0 of 6 supported claims flagged; they miss the wrong conditional and over-generalisation.
5. Version drift is real and cheap to check: r1's superseded claim was right when written (v3) and wrong after v4;
   a version note in cite-check needs 0 extra API calls (G1), and `dev lit read <id>v1` silently serves the current
   copy (G3) -> #701 must read the pinned version.

## Contradictions
- G1 puts receipts last; the pilot (G2) says misses are coverage ("never fetched"), which receipts address. Resolved:
  receipts measure coverage, but the cheaper forcing function is the auditor's own rule (every numeric claim re-read
  in its cited section, #710) plus cite-check's full coverage; receipts stay a note until their false-refusal rate is
  known.
- G3's cards prove a chain of quotes, not the right population or conditional; the pilot shows the auditor does catch
  conditionals when it reads the section. Cards and the auditor are complements: cards for numbers, the reader for
  conditions.

## Weak or single-source
- The pilot is one run on one note (N = 9 plants, 12 controls); its interval reaches the middle branch.
- Extraction evidence is medical; transfer to CS papers ASSUMED.
- All fidelity verdicts in r1, G2 and G3 are single-rater (BELIEVED).

## Stop
Stopped after round 2 (the default). N = 5 > 0 would allow one more round, but every open question left is a
measurement of a mechanism that does not exist yet: the blind card reader's catch rate, receipts' false-refusal rate,
the auditor's catch rate after a Blocking-severity rule and forced re-reads. Each belongs in a build issue's DONE WHEN
(re-run this pilot, N >= 2 notes), not in another literature round.

## Housekeeping for synthesis
- tests/test_scrub.py fails on r2-proof-of-reading.md:214 (a source project's user string); fix before the PR.
