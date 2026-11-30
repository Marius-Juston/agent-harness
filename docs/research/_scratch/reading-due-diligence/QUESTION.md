# Question (#708)
How do we make research agents in a harness-run repository actually read papers — find the full text, read the
sections a claim rests on, understand methods, numbers and limitations, and leave proof of that reading — rather than
skim abstracts and paraphrase? Which mechanisms close which failure, and at what cost?

## Decision it serves
Which changes to make to `dev lit`, cite-check, the researcher / research-auditor agents and the research skill, in
what order, so a note's claims (and a paper built on them) carry no factual errors about the sources.

## Scope
- Today's behaviour, measured: how often researchers read full text vs abstracts, how many sections per claim, where
  quotes fail, which failures reach merged notes (local transcripts, notes, cite-check output).
- Evidence from the literature: LLM citation / attribution faithfulness, reading depth on long documents, verification
  methods (claim-entailment / NLI checks, chain-of-verification, self-consistency, adversarial review), with effect sizes.
- Mechanisms and their cost: read receipts (cite-check requires the cited section was actually fetched), per-paper
  extraction cards (method, N, effect, limitations), claim-to-quote entailment checks, adversarial re-reading,
  structured PDF parsers (GROBID, docling, marker, MinerU, Nougat), vision reads of rendered pages.
- Out of scope: paywalled access (tdm-compliance.md), search recall (lit-search-quality.md).

## Known (paths)
- docs/research/lit-search-quality.md §10 (#698: tables/math fidelity) and the reach measurement in #706's context.
- docs/research/tdm-compliance.md §7 (abstract-only claims), docs/research/research-eval.md (known-answer eval),
  docs/research/researcher-effort.md, docs/research/harness-efficiency.md.
- devkit/citecheck.py, devkit/fulltext.py, devkit/lit.py; plugins/harness-ops/agents/researcher.md,
  research-auditor.md; plugins/harness-ops/skills/research/SKILL.md.
- In flight: #699 #700 #701 #702 #703 #705 #706 #707.
