findings that changed the recommendation: 7, new primary sources: 31

# Gaps after round 1 (#708)

Read from the three hand-backs (r1-reading-today.md, r2-literature-mechanisms.md, r3-tools-and-against.md).

## Findings that changed the recommendation
1. Researchers read full text for 24 % [19, 29] of the papers they newly cite (61 of 256, 38 runs); median 2
   sections when they do. Auditors made no full-text call in 15 of 35 runs and read no single section in 28 of 35.
   The leading answer before round 1 ("the tools now read well, tell agents to use them") is not enough: the
   behaviour, not only the tooling, is the gap (r1).
2. Only 7 of 135 merged SOURCED paper claims carry a quote cite-check found in the full text; the #512 rule is strict
   only on touched lines, and the parser sees 135 claims for 309 paper links (r1). The gate's coverage, not its rule,
   is the hole.
3. 4 of 15 sampled merged claims are not fully supported (wrong N, wrong conditional, abstract over-generalisation,
   superseded arXiv version); 5 of the 11 supported omit a limitation or effect size (r1). Error classes match
   #698/#701.
4. A deterministic quote-in-cited-section check catches what LLM judges miss (judges catch 36.5-82.7 % of wrong-page
   citations; in 92 % of misses the quote was not on the cited page) (r2). Keep the string check as the gate.
5. Entailment judges are flaggers, not gates: AUC 0.87-0.90 but 3-6x disagreement on rate, 0.27-0.30 agreement on
   which to flag, 37 % catch of on-topic miscitations at a tuned threshold (r2).
6. Per-paper structured extraction checked by a reader has the strongest effect evidence (9.0 % vs 11.0 % item errors,
   N = 9,341 items, and faster); remaining errors are omissions (r2). Quote-first writing halves check time (r2).
7. Self-attested checklists do not move behaviour (IICARus: 0 -> 0 full compliance); 91 % of today's cite-check
   problems are form; a matching quote does not prove use (2.9-14.8 % unused-but-cited passages); explicit accuracy
   instructions increased overgeneralisation (r3, r2). Any new rule must be checked by reading the source itself.

## Contradictions
- r2 "keep the quote check as the gate" vs r3 "a matching quote does not prove reading": both hold. The quote check
  is necessary (it catches wrong-section and invented quotes) and not sufficient (it misses a true quote used for the
  wrong claim: r1's wrong-conditional and wrong-N cases had real sentences nearby). Resolution needs a second check
  that compares the claim's numbers and conditions with the quoted passage.
- r2 "independent second reader" vs r2 "two models agreeing is not proof" (7.9 % of agreed fields wrong): a second
  reader helps only if blind to the draft and asked open questions, not yes/no.

## Weak or single-source
- Extraction error rates rest on systematic-review studies in medicine (r2); transfer to CS papers is ASSUMED.
- The Annals numbers are a medRxiv preprint (r2).
- r1's fidelity verdicts are one rater (BELIEVED); 15 claims gives a wide interval [11 %, 52 %].
- No study measures read receipts or a quote check on research notes end to end (r2).

## Unanswered (round 2)
- G1 Proof of reading: can `dev lit read` / the arxiv MCP leave a receipt (paper, section, time, agent) that
  cite-check requires for each SOURCED paper claim, and is it worth it? Would receipts have flagged r1's four failing
  claims? How is it gamed (read once, cite anything)? Cost in tokens and friction. And the backfill: what does it take
  to run the strict quote rule over all 135 + unparsed claims?
- G2 Does auditing catch errors? A planted-error pilot: copy a merged note, plant r1's error classes (wrong N, wrong
  column, wrong conditional, superseded version, dropped limitation) in a known subset, run research-auditor
  (post-#710) and measure catch rate and false alarms. This is the round's contrarian test of "more auditing".
- G3 Extraction cards: what fields (design, N, effect + interval, conditions, limitations, the table cells used),
  where they live (repo vs cache), quote-first drafting from them, a blind second reader, PDF-only papers via rendered
  pages; evidence from the snowballed extraction literature (doi:10.1136/bmjebm-2025-114044,
  doi:10.64898/2026.02.25.26347053, doi:10.1186/s12874-017-0431-4, doi:10.1002/jrsm.1732, doi:10.1136/bmjebm-2024-113199).

## Snowball (2026-11-30)
`uv run dev lit snowball 2607.08700 2607.11192 2608.12571 2608.24306 10.7326/annals-25-00739 10.1002/jrsm.1710
2403.17104 -n 20`: 20 candidates, mostly LLM data extraction for evidence synthesis; two seeds not in OpenAlex
(2608.24306, 2403.17104). The five DOIs under G3 go to round 2.

## Stop or loop
Default 2 rounds: run round 2 on G1-G3 only.
