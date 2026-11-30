# r2 (round 2, G3): per-paper extraction cards and quote-first drafting (#708)

Search coverage: discovery 2026-11-30: OK (openalex, s2 answered) on all 7 `dev lit search` calls of this round (no
partial line). note: 3 of the 5 snowballed DOIs had no reachable full text through `dev lit read`:
doi:10.1136/bmjebm-2025-114044 (no open-access copy, used `abstract-only`), doi:10.1002/jrsm.1732 (Wiley HTTP 403;
used only through a secondary summary) and Buscemi 2006 (doi:10.1016/J.JCLINEPI.2005.11.010, no open-access copy;
used only through the Mathes review). Scripts: [scripts/r2_card_check.py](scripts/r2_card_check.py) (output in
[scripts/r2_card_check_2026-11-30.txt](scripts/r2_card_check_2026-11-30.txt)), [scripts/r2_card_cost.py](scripts/r2_card_cost.py),
and 7 prototype cards in [scripts/cards/](scripts/cards/).

## Answer

- **The evidence supports per-paper extraction. Omissions are the error to design against, not fabrication.**
  Across the extraction studies read, omission is the largest error class: 87.8 % of all LLM extraction errors in one
  58-trial benchmark, and the most common class in a prospective study of 9,341 items. Fabrication is under 1 % of
  items in both human and AI arms. Numeric and outcome fields are the least accurate. Interventions that use a second
  pass that is independent and specific work: dual independent extraction, a second model, or field-specific prompts.
  Interventions where the same reader re-reads with their own draft in view barely move recall: self-reflection
  gained +1.8 points.
- **Design.** Build a TOML card per paper in `docs/research/papers/`. Each field holds a value, a verbatim quote of
  the source and a locator. An effect field also names its population and its conditions (`given`), and the table
  cell it came from. A note's claim cites the card fields it rests on. Cite-check then runs three deterministic checks
  (prototype below, VERIFIED on r1's sample):
  - A: each card quote sits in its cited section;
  - C: each number in a card value is in that field's quote;
  - B: each number in a claim is in the card fields it cites, and an effect is only paired with its own population.
- **What that catches, on r1's 4 failing claims.** B flagged 2 of 4: wrong N (F10) and superseded version (F13). It
  passed 6 of 6 supported claims. It cannot see a wrong conditional (F11) or an abstract over-generalisation (F12).
  Those need the blind second reader. The reader gets the card's field names and locators, not its values or the note.
  It answers open questions; a script diffs the answers against the card, and the auditor adjudicates against the
  source.
- **Cost.** A card read from its cited sections takes about 2.6k input tokens (0.96k-5.0k), against about 25.6k for
  the whole paper. That is $0.02-0.07 of researcher spend and $0.015-0.04 of blind-check spend per card at Opus 5.5
  list prices. The fixed cost is one auditor run per note ($0.93-1.48, r3).
- **Strongest objection.** A card is written by the same agent that writes the claim. It can be filled after the
  claim, from the claim (post-rationalisation), and its required fields are form (IICARus, r3). The deterministic
  checks prove that the card quotes the paper and that the claim quotes the card. They do not prove the card has the
  right population, conditional or limitation. Only the blind reader tests that, and its own agreement leaves 6-8 %
  of fields wrong.

## 1. Extraction error rates by field type (SOURCED)

The studies are on clinical-trial reports (systematic-review data extraction); transfer to CS and ML papers is
ASSUMED.

| Field type | Measured | Source |
|---|---|---|
| Omission (missed field) | 87.8 % of LLM errors; outcome-measure errors 95.2 % missing | Li et al. 2026, §3.3.1, App. B.5 |
| Omission | most common error with and without AI: 5.5 % vs 6.2 % of 9,341 items | Gartlehner et al. 2025, Table 3 |
| Numbers / outcomes | concordance lowest for outcomes (75.9 %) vs study characteristics (83.3 %); string fields more accurate than numeric or mixed | Gartlehner et al. 2025, Results |
| Numbers | statistical-result recall 0.214-0.760 vs study information 0.521-0.841 across models and prompts | Li et al. 2026, §3.1 |
| Numbers | numeric accuracy 63.3 % to 99.0 % across the only two studies with numeric strata | Between-setting meta-analysis 2026, §3.6 |
| Conditions (wrong group, subgroup, denominator) | 10.3 % of errors are incorrect values, e.g. "10% male in total instead of 5% in the intervention group"; participant fields 24.6 % incorrect values | Li et al. 2026, §3.3.1, App. B.5 |
| Conditions | misallocation 57.1 % of 1,542 errors over 23,069 cells | Fan et al. 2026 (`abstract-only`) |
| Conditions | discordance from ill-defined items, e.g. intention-to-treat vs per-protocol results | Gartlehner et al. 2025, Results |
| Fabrication | 0.8 % (AI-assisted) vs 0.5 % (human) of items; 10 false-data errors in each arm, of 5,100 variables extracted in total | Gartlehner et al. 2025, Table 3; Lee et al. 2026, Table 6 |
| Limitations | no study measured limitation extraction; nearest: quality-assessment fields recall 0.70-0.78 | Li et al. 2026, §3.1 |

Evidence lines:

- Omission dominates in the benchmark (87.8 %, 19,470 instances): "were missing fields. This strongly indicates that current methods and LLM combinations are still challenged" (SOURCED, [What Level of Automation is Good Enough? A Benchmark of Large Language Models for Meta-Analysis Data Extraction](https://arxiv.org/abs/2507.15152), Li, Mathrani and Susnjak 2026, Research Synthesis Methods, §3.3.1)
  against: "large language model data extraction omission missed data dominant error type" → no contrary result in the first 5; Fan et al. 2026 (abstract) ranks misallocation first (57.1 %) and omission second (23.2 %), so the order depends on the error taxonomy
- The prospective study agrees on the ranking, 5.5 % (AI-assisted) vs 6.2 % (human-only) of items missed: "The most common errors for both approaches were missed data" (SOURCED, [AI-Assisted Data Extraction with a Large Language Model: A Study Within Reviews](https://doi.org/10.1101/2025.03.20.25324350), Gartlehner et al. 2025, medRxiv preprint of the Annals paper, §Results)
  against: "LLM data extraction error types missed misallocated fabricated" → Lee et al. 2026 (Table 6) also ranks missed or omitted data first in both arms (18.5 % and 17.4 % of errors)
- Wrong-group numbers are the commission error. The incorrect values "typically involved wrong numerical data, misaligned subgroup details, or misinterpreted statistical results" (SOURCED, [What Level of Automation is Good Enough? A Benchmark of Large Language Models for Meta-Analysis Data Extraction](https://arxiv.org/abs/2507.15152), Li, Mathrani and Susnjak 2026, §3.3.1) `single-source`
  against: "LLM extraction wrong subgroup intervention group value error" → no contrary result; Fan et al. 2026 (abstract-only) reports misallocation as its largest class, the same direction
- Numeric fields vary most between settings. "Across the two studies, numerical-data accuracy ranged from 63.3% to 99.0%" (SOURCED, [High Average Accuracy Coexists with Substantial Between-Setting Variability: A Systematic Review and Meta-analysis of Large Language Models for Data Extraction in Evidence Synthesis](https://doi.org/10.21203/rs.3.rs-11332938/v1), 2026, Research Square preprint, §3.6) `single-source`
  against: "LLM numeric data extraction accuracy tables randomized trials" → its own pooled item accuracy is 86.4 % (95 % CI 62.6-96.0, prediction interval 19.2-99.4, §3.4): no single rate transfers
- The largest LLM-only study is reachable only as an abstract: 6.6 % (95 % CI 5.4-8.2) of 23,069 cells wrong for Claude 3.5 Sonnet on 664 trials, misallocation 57.1 % and omission 23.2 % of errors: "The overall error rate for data extraction was 6.6%" (SOURCED, [Evaluating data extraction error by a large language model from randomised controlled trials: a large-scale empirical study](https://doi.org/10.1136/bmjebm-2025-114044), Fan et al. 2026, BMJ Evidence-Based Medicine, abstract, `abstract-only`)
  against: "LLM data extraction error rate randomised trials Claude" → Gartlehner et al. 2025 measure 9.0 % with human verification on 9,341 items; the between-setting meta-analysis pools 86.4 % accuracy with a 19.2-99.4 % prediction interval

**Papers contradict themselves, and that is a card field.** In 3 of the 7 extraction papers read this round, the text
and a table disagree (VERIFIED, read in this round):
- Mathes et al. attribute Buscemi's difference to "inaccuracy (risk difference 52.9%, p = 0.308)" in the text, while
  their Table 3 lists "Omission RD 6.6% (p = 0.308)".
- Lee et al. give overall accuracy as 85.8 and 85.3 in the text, but 84.1 and 83.6 in Table 4.
- Li et al. give the study-design over-generalisation rate as 4.1 % in the text and 5.2 % in Table 6.
A card that records the cell (`Table 3, row Omission`) rather than the prose exposes this. A `conflicts` field
records it instead of letting the reader silently pick one value (BELIEVED).

## 2. What reduced extraction errors, and at what time cost (SOURCED)

| Mechanism | Effect | Cost | Source |
|---|---|---|---|
| Dual independent human extraction vs one extractor plus a verifier | total errors RD 21.7 % (p = 0.019) in favour of dual; 30 RCTs | +49 min | Buscemi 2006 via Mathes et al. 2017, Table 3 (secondary) |
| Reviewer experience | no effect: errors 24.3-26.4 % (p = 0.91) | | Horton 2010 via Mathes et al. 2017, Table 3 (secondary) |
| LLM first pass, human verifier (vs human plus human verifier) | items in error 9.0 % vs 11.0 % | 84 vs 125 min median per study | Gartlehner et al. 2025 |
| Quote-backed AI assistant (Elicit shows source quotes), human decides | accuracy MD 0.57 (95 % CI -1.29 to 2.43) on 0-100: noninferior | 48.5 vs 73.3 min per study (MD 24.8, CI 18.8-30.8) | Lee et al. 2026, Tables 4-5 |
| Two different models, agreement as the filter | test set: 87 % concordant, accuracy 0.94 vs 0.89-0.90 single | $3.40 per publication | Khan et al. 2025 |
| Cross-critique (each model sees the other's answer) | 25 of 49 discordant converge; converged accuracy 0.76 | +$2.06 per publication | Khan et al. 2025 |
| Self-reflection (same model re-reads its own output with the paper) | recall +1.8 %, precision +0.1 % | one more pass | Li et al. 2026, §3.1.1 |
| Three-model merge | recall +5.9 %, precision +2.0 % | 3 extractions | Li et al. 2026, §3.1.1 |
| Field-specific (customised) prompts | recall +14.8 %, precision -0.8 % | prompt work | Li et al. 2026, §3.1.1 |
| Open vs yes/no verification questions | yes/no worse; models agree with stated facts | none | CoVe 2024 |

Evidence lines:

- Re-reading your own draft barely helps: self-reflection gained +1.8 recall and +0.1 precision, "suggesting that while instructing models to review and revise their responses may lead to more reliable outputs, it does not significantly aid with retrieving additional relevant information" (SOURCED, [What Level of Automation is Good Enough? A Benchmark of Large Language Models for Meta-Analysis Data Extraction](https://arxiv.org/abs/2507.15152), Li, Mathrani and Susnjak 2026, §3.1.1) `single-source`
  against: "self-reflection self-correction LLM information extraction recall improvement" → LA-RL (arXiv 2607.23420, abstract only) also reports that free-form self-reflection rarely corrects structured extraction
- Field-specific prompts did most: "Customised EXT delivered the biggest recall increase, with an average gain of 14.8% across data categories and models" (SOURCED, [What Level of Automation is Good Enough? A Benchmark of Large Language Models for Meta-Analysis Data Extraction](https://arxiv.org/abs/2507.15152), Li, Mathrani and Susnjak 2026, §3.1.1) `single-source`
  against: "self-reflection self-correction LLM information extraction recall improvement" → LA-RL (arXiv 2607.23420, abstract only) also reports that free-form self-reflection rarely corrects structured extraction; no study found where it helps much
- Seeing the other reader's answer makes convergence cheap. After cross-critique 25 of 49 discordant pairs agreed, with "concordant responses upon cross-critique with a mean accuracy of 0.76" (SOURCED, [Collaborative large language models for automated data extraction in living systematic reviews](https://doi.org/10.1093/jamia/ocae325), Khan et al. 2025, JAMIA, §Results). Blind agreement was 0.94 on the same test set (same section): about 24 % of converged answers stay wrong, against 6 % of blind agreements (VERIFIED arithmetic).
  against: "two large language models concordance data extraction errors both wrong" → r2's Vivekanantha et al. 2026 (384 fields) finds 7.9 % of agreeing fields wrong, the same order as 6 %; the between-setting meta-analysis warns "agreement between multiple LLMs does not establish validity when the systems share assumptions" (§4.4)
- Open questions beat yes/no. "we find the model tends to agree with facts in a yes/no question format whether they are right or wrong" (SOURCED, [Chain-of-Verification Reduces Hallucination in Large Language Models](https://arxiv.org/abs/2309.11495), Dhuliawala et al. 2024, ACL Findings, §4.3) `single-source`
  against: "LLM self-verification sees own answer confirmation bias verification independent" → no extraction-specific test found; CoVe's tasks are closed-book QA
- Reruns err in different places, which is why a second independent pass finds new errors. In the proof-of-concept rerun, "the errors occurred in different data elements in five out of six cases" (SOURCED, [From promise to practice: challenges and pitfalls in the evaluation of large language models for data extraction in evidence synthesis](https://doi.org/10.1136/bmjebm-2024-113199), Gartlehner et al. 2024, BMJ Evidence-Based Medicine, §Test-retest reliability) `single-source`
  against: "LLM extraction test-retest reproducibility repeated runs" → not searched beyond this round; N = 6 errors
- Dual independent human extraction made fewer errors: "risk difference 21.7%, p = 0.019) in favor of double data extraction" and "double data extraction took 49 min longer" (SOURCED, [Frequency of data extraction errors and methods to increase data extraction quality: a methodological review](https://doi.org/10.1186/s12874-017-0431-4), Mathes, Klaßen and Pieper 2017, BMC Medical Research Methodology, §Results, summarising Buscemi 2006, not reachable) `single-source`
  against: "double independent data extraction versus single extraction with verification errors" → no newer comparative study; an RCT of AI-assisted vs human double extraction is only a protocol (BMJ Open 2025, doi:10.1136/bmjopen-2025-106546)
- The reference standard itself errs, so a blind adjudicator must decide discordances against the paper. Claude 2 "detected 21 minor errors in the human-led reference standard" (SOURCED, [From promise to practice: challenges and pitfalls in the evaluation of large language models for data extraction in evidence synthesis](https://doi.org/10.1136/bmjebm-2024-113199), Gartlehner et al. 2024, §Benchmark bias). In the prospective study, "since we adjudicated only discordant data extractions, we have missed instances where extraction results were concordant but both extractions were incorrect" (SOURCED, [AI-Assisted Data Extraction with a Large Language Model: A Study Within Reviews](https://doi.org/10.1101/2025.03.20.25324350), Gartlehner et al. 2025, §Limitations)
  against: "data extraction reference standard errors adjudication" → no contrary result; the between-setting meta-analysis §4.5 asks for verification of high-consequence variables "even when both extraction streams agree"
- Quote-backed assistance saved time without losing accuracy, but with two extractors. Time with preparation was 48.5 vs 73.3 minutes, a mean difference of 24.8 minutes: "The mean time-to-complete difference between arms was 24.8 minutes" (SOURCED, [Accuracy and efficiency of using artificial intelligence for data extraction in systematic reviews. A noninferiority study within reviews](https://doi.org/10.64898/2026.02.25.26347053), Lee et al. 2026, medRxiv, §Results) `single-source`
  against: "AI-assisted extraction supporting quotes verification time" → r2's attribute-first study (Slobodkin et al. 2024) found verification time -41 to -53 % with highlighted spans, the same direction; Lee's design has N = 2 extractors, so extractor effects are confounded

## 3. The card (design; BELIEVED unless marked)

### 3.1 Fields

One TOML file per paper. TOML is parsed by Python's stdlib `tomllib`, unlike YAML; devkit is stdlib-only. Every
field carries `value`, `quote` (a string or a list, one quote per number), `at` (a locator `dev lit read` resolves)
and an `id`.

| Field | Content | Why (evidence) |
|---|---|---|
| `paper`, `title`, `version` | arXiv id with `vN`, or DOI plus "preprint" or "journal" | F13 superseded version (r1) |
| `read` | date, copy kind (`latex`, `arxiv-html`, `jats`, `pdf-text`, `rendered-page`), sections read | proof of what was read; the copy kind sets how strict check A can be |
| `design` | study type, randomisation, comparator, preregistration | phase/design mix-up (F10) |
| `population[]` | id, who or what, N with its denominator (assigned, analysed, valid) | wrong N (F10); denominator traps (§1) |
| `effect[]` | id, outcome, value, interval (CI, SD, range, or `not reported`), unit, `population` id, `given` (conditions: model, dataset, split, metric definition, analysis set), `cell` (Table N, row, column) when tabular | wrong conditional (F11), wrong column (#698), effect size omitted (F14) |
| `limitation[]` | authors' stated limitations, with quote; `noticed` for the reader's own (BELIEVED, no quote) | omitted limitation (F14) |
| `not_reported[]` | fields the paper does not give, e.g. "no CI" | makes omission visible: an empty field and an absent result look alike otherwise (§1: omission is the dominant error) |
| `conflicts[]` | places the paper disagrees with itself (text vs table) | 3 of 7 papers read (§1) |

Rules:
- An `effect` must name a `population`. An effect located at `Abstract` is refused when the full text is reachable,
  which extends today's cite-check rule.
- Field-specific prompts gave the biggest recall gain in §2. The researcher agent should therefore carry a short
  field checklist with an example per kind, not a generic "extract the key facts" (BELIEVED, by analogy).

### 3.2 Where it lives: the repository, not the lit cache

- The lit cache is `<git-common-dir>/devkit/lit/`. It is untracked, per machine and kept 14 days (VERIFIED,
  `devkit/lit.py` module docstring and `CACHE_DAYS`). A card there is not reviewed in the PR, not seen by CI and
  gone in two weeks.
- So cards go in `docs/research/papers/<arxiv-ID or doi-slug>.toml`, behind a `[tool.devkit] papers_dir` key whose
  default fits the template, per CLAUDE.md's generic-over-specific rule.
- One card serves every note that cites the paper.
- Size: the 7 prototype cards are 7,543 bytes in total, about 1.1 KB each (VERIFIED, `wc -c`). Cards hold short
  quotes, not full text (tdm-compliance.md governs reuse).

### 3.3 How a note's claim cites a card

```
... 75 Phase 2 participants (SOURCED, [Echoes of AI: ...](https://arxiv.org/abs/2507.00788v2), Borg et al. 2025,
§4.1.2; card [e1, lim1](papers/arxiv-2507.00788.toml))
```

- The verbatim quote moves from the note into the card. The note keeps the link, the locator and the field ids.
- Recommendation-driving claims must cite a card. Context-only claims may keep today's quote form. This targets the
  load-bearing claims r3 wants to cap, rather than every link.

### 3.4 What cite-check can check deterministically (prototype VERIFIED on r1's sample)

[scripts/r2_card_check.py](scripts/r2_card_check.py) prototypes the checks with devkit's own `fulltext.contains`
and `FullText.locate`. I wrote 7 cards for papers in r1's fidelity sample, then ran r1's claims, as merged, against
them.

| Check | Rule | Result on the sample (VERIFIED) |
|---|---|---|
| A card vs paper | each field's quote is in its `at` section | 23 of 23 fields pass. Not a detection test: I wrote them with the paper open; #512's tests cover the failing side |
| C card vs itself | each number in `value` is in that field's quote | flags 4 of 23 fields. Each holds a correct number taken from outside its quote (e.g. 519 and 95.6 beside a quote that says only 496 and 23). C is what makes B mean anything: without it a card value can carry an unquoted number into a claim |
| B claim vs card | each number in the claim is in the cited fields (with the effect's population); a cited population must be the effect's own | flags F10 (151 not in the Phase 2 effect, or "population n-all is not the one the cited effects were measured on") and F13 (4.62, 6.10, 127 not in a v4 card); passes 6 of 6 supported claims; misses F11 (no number at stake) and F12 (the claim's 116 is in the card) |
| version | card `version` = the latest arXiv version (#701) | not prototyped: `dev lit read 2605.17062v1` returns the unversioned current PDF (VERIFIED: `ARXIV_ID` drops `vN`), so today a reader cannot record which version it read |

- The catch rate is 2 of 4 failing claims, with no false flags on 6 supported ones. That is a tiny sample, the
  failing claims were r1's (not planted blind), and I chose the cited fields. Read it as "the checks work as
  specified", not as a rate.
- One false-alarm source showed: "Claude Sonnet 4.6" contributes 4.6 to C2's missing numbers. Numbers inside model
  names need to be in the card's `given`, or be exempt when written in backticks.
- PDF-only papers (#700): a field read from a rendered page has `read.copy = "rendered-page"`, `at = "p. 7"` and
  `cell = "Table 2, row 'Transformer (base)', column 'EN-FR BLEU'"`. Check A then weakens to "the value's numbers
  occur in pypdf's text of that page". pypdf keeps the digits even when it loses the columns: r3's probe got
  `39.2 1.0 · 1020`. This catches invented numbers, not wrong columns. Wrong columns go to the blind reader, who
  re-renders the page. Where LaTeX source exists, #699's cell check replaces both.

### 3.5 Quote-first drafting (the researcher's order)

1. Outline, then read only the sections the card's fields need.
2. Write each field quote first. The value is read off the quote, which check C enforces.
3. Draft the note's claims from cards, never from memory. A claim may not introduce a number its cited fields lack,
   which check B enforces.
4. Write the note's caveats from `limitation[]`, `not_reported[]` and `conflicts[]`.

This is attribute-first generation (r2: verification time -41 to -53 %). It is also Anthropic's quote-extraction
advice for long documents. It closes numeric drift but not word drift: 42 % of unsupported attribute-first sentences
were partially supported (r2).

### 3.6 The blind second reader

- Who: research-auditor, in a fresh context. Ideally a different model: blind agreement left 6 % wrong in Khan,
  7.9 % in Vivekanantha, with different model families (§2).
- What it gets: a stripped card from a deterministic tool (proposed `dev research card --blind <file>`). It holds
  the paper id and version, each field's id, kind, `at` and outcome name. It does not hold values, quotes, `given`
  or the note. Blindness is enforced by the tool, not by an instruction.
- What it does: reads the cited sections (and the rendered page for `rendered-page` fields). It answers open
  questions per field: "What N does §4.1.2 report, for which group? What value and interval for outcome X, under
  which conditions? What limitations do the authors state?" It never asks yes/no (CoVe, §2).
- Diff: a script compares numbers and population ids. Each discordance is adjudicated by the auditor against the
  source, not by vote (Gartlehner's design, §2).
- Then, and only then, the auditor reads the note's claim beside the card and checks the conditional (F11) and the
  generalisation (F12). Neither is deterministic.
- Agreement is not proof: concordant-wrong fields exist and are invisible to a discordance-only design (§2). One
  agreed field per note is re-read in full at random, and the result is logged so a catch rate accrues.

## 4. Token and dollar cost per paper (VERIFIED measurements; ASSUMED turn counts)

From [scripts/r2_card_check_2026-11-30.txt](scripts/r2_card_check_2026-11-30.txt) and
[scripts/r2_card_cost.py](scripts/r2_card_cost.py), at the `claude-opus-5-5` list prices in `devkit/config.py`:

| Step | Tokens | $ |
|---|---|---|
| sections a card cites (7 papers) | mean 2,596, range 960-4,980 | |
| whole paper instead | mean 25,593 | |
| researcher: read cited sections + draft card (~538 output tokens; sections stay in context 30 turns) | | 0.021-0.066 (mean 0.039) |
| researcher: whole paper + card | | 0.292 |
| blind reader per card: re-read + ~400 tokens of open answers | | 0.015-0.043 |
| one rendered PDF page (1,500-3,000 text + 1,568 image tokens, Claude docs via r3) | 3,068-4,568 | 0.034-0.050 |
| fixed: one auditor run per note | | 0.93-1.48 (r3, repo-E transcripts) |

- A note resting on 5 cards adds about $0.20 of researcher spend and $0.13 of reader spend. The fixed auditor run
  then dominates.
- Human analogues: 84-125 minutes per study (Gartlehner 2025), 48.5-73.3 (Lee 2026). For two LLMs, Khan et al. 2025
  report $3.40 per publication, averaging 12,698 text tokens plus 7.6 page images.
- What these numbers leave out: friction and retries when checks A-C fail, and the 135-claim backfill r1 counted
  (about 100 papers at roughly $0.04 each to read, plus review; ASSUMED).

## 5. Strongest objection, and the answer

- **Objection.** The card is self-attested. The agent who writes the claim writes the card, and can write it after
  the claim, choosing the populations and numbers that make check B pass. Post-rationalised citation is 2.9-14.8 %
  even under controls (r3). Self-attested checklists moved compliance 0 → 0 (IICARus, r3). Checks A-C prove a chain
  of quotes, not that the card picked the right group, conditional or limitation. Omission, the dominant extraction
  error (§1), is exactly what a self-filled card leaves out without any check failing. Transfer from clinical RCT
  reports, which follow CONSORT, to CS papers is ASSUMED. Fan et al.'s abstract links better reporting to fewer
  errors, so less standardised CS papers may do worse.
- **Answer, partial.**
  - The design makes nothing depend on the card's honesty alone.
  - B's population binding turned r1's wrong-N claim into a failure, whichever population the writer cited.
  - The blind reader re-derives values without seeing the card, which IICARus did not have (its checklists were never
    checked against the manuscripts).
  - What remains unmeasured is whether a blind reader on this harness catches F11, F12 and F14 at a useful rate. G2's
    planted-error pilot should include card-backed notes, so the catch rate is measured, not assumed.

## Open gaps

- No study measured extraction of limitations specifically; the `limitation[]` field rests on r1's F14 count (5 of
  11), not on an effect size.
- No catch rate for the blind-reader protocol on this harness (feed G2's planted-error pilot cards).
- `dev lit read` cannot read or report a specific arXiv version (VERIFIED above); version-pinned cards need #701
  plus a `--version` read.
- PDF bodies that parse under one heading lose their locators for cards. Mathes, Lee and Gartlehner 2025 all came
  back as one "Abstract" or "Introduction" section of 4,000-6,600 words, so `at` falls back to the whole text, and
  the section-read cost of a card is the whole paper. This is the parser gap r3 noted for IICARus.
- The Annals version of Gartlehner 2025 and Konet 2024 (Research Synthesis Methods, HTTP 403) were not read; Konet's
  PDF-parsing finding is known only through the meta-analysis's §4.4 summary.

## Sources fetched (2026-11-30)

- Full text via `dev lit read`: [Frequency of data extraction errors and methods to increase data extraction quality: a methodological review](https://doi.org/10.1186/s12874-017-0431-4) (whole PDF, incl. Tables 1-3); [Accuracy and efficiency of using artificial intelligence for data extraction in systematic reviews. A noninferiority study within reviews](https://doi.org/10.64898/2026.02.25.26347053) (whole PDF, Tables 3-7); [AI-Assisted Data Extraction with a Large Language Model: A Study Within Reviews](https://doi.org/10.1101/2025.03.20.25324350) (whole PDF); [From promise to practice: challenges and pitfalls in the evaluation of large language models for data extraction in evidence synthesis](https://doi.org/10.1136/bmjebm-2024-113199) (Europe PMC XML, 7 sections); [What Level of Automation is Good Enough? A Benchmark of Large Language Models for Meta-Analysis Data Extraction](https://arxiv.org/abs/2507.15152) (§2.1, §2.2 steps, §2.3.1, §3.1-3.1.3, §3.3.1, §4.1, §4.4, App. B.5); [Collaborative large language models for automated data extraction in living systematic reviews](https://doi.org/10.1093/jamia/ocae325) (medRxiv PDF, whole); [High Average Accuracy Coexists with Substantial Between-Setting Variability: A Systematic Review and Meta-analysis of Large Language Models for Data Extraction in Evidence Synthesis](https://doi.org/10.21203/rs.3.rs-11332938/v1) (Abstract, §3.4, §3.6, §3.7, §4.4, §4.5); [Chain-of-Verification Reduces Hallucination in Large Language Models](https://arxiv.org/abs/2309.11495) (two §4.3 paragraphs).
- For the prototype cards: arXiv 2507.00788 (Abstract, 4.1.2, 6.4), 2605.17062 (1, 5.1, 7), 2406.10279 (5.1, 5.3, 5.4), 2601.14470 (2.2, 3.1), 2602.14878 (1, 5.1), 2605.07135 (I, VI-B), 2605.15184 (3.1, 4.1.3).
- Abstract only: [Evaluating data extraction error by a large language model from randomised controlled trials: a large-scale empirical study](https://doi.org/10.1136/bmjebm-2025-114044) (no open-access copy); BMJ Open 2025 protocol (doi:10.1136/bmjopen-2025-106546, outline only); LA-RL (arXiv 2607.23420, abstract in search results).
- Not reachable: doi:10.1002/jrsm.1732 (HTTP 403), doi:10.1016/J.JCLINEPI.2005.11.010 (no open-access copy), doi:10.1055/a-3015-1202 (OSF stubs only), doi:10.1016/j.jbi.2026.105086 (no open-access copy).
- Local: `devkit/lit.py`, `devkit/fulltext.py`, `devkit/citecheck.py`, `devkit/config.py` (prices); issues #699, #700, #701 (open).
