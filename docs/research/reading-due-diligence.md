# Research: Making research agents actually read papers

Status: v1.3 (2026-12-01). Issue: #708; §4.3.1 added by #726 (the planted-error rerun on 2 notes after #742); §4.4.2 added by #728 (the card pilot); §2.1.1 (#727) and §4.2.2 (#729) re-measure reading and receipts on live runs. Two research rounds (six round files) and a blind planted-error pilot; synthesis.
Labels: SOURCED = cited and fetched; VERIFIED = measured in this repo (script named); BELIEVED = judgment; ASSUMED = unchecked premise.
Search coverage: `discovery 2026-11-30: OK, partial (s2 down; openalex answered)` (the worst line, on 5 of 24 searches in r2 and in r3 and G1; every other search answered `OK (openalex, s2 answered)`). note: 3 of the 5 snowballed extraction DOIs had no reachable full text (one used `abstract-only`, two only through a secondary review); two human-factors papers (surgical checklists, alert overrides) are abstract-only context in r3.
Companions: [lit-search-quality.md](lit-search-quality.md) §10 (#698, tables and math), [tdm-compliance.md](tdm-compliance.md) §7-8 (abstract-only claims, refused copies), [research-eval.md](research-eval.md) (known-answer eval), [researcher-effort.md](researcher-effort.md) (researcher cost).
Round files: [QUESTION.md](_scratch/reading-due-diligence/QUESTION.md), [r1-reading-today.md](_scratch/reading-due-diligence/r1-reading-today.md), [r2-literature-mechanisms.md](_scratch/reading-due-diligence/r2-literature-mechanisms.md), [r3-tools-and-against.md](_scratch/reading-due-diligence/r3-tools-and-against.md), [gaps-r1.md](_scratch/reading-due-diligence/gaps-r1.md), [r2-proof-of-reading.md](_scratch/reading-due-diligence/r2-proof-of-reading.md), [r2-extraction-cards.md](_scratch/reading-due-diligence/r2-extraction-cards.md), [r2-audit-pilot.md](_scratch/reading-due-diligence/r2-audit-pilot.md), [gaps-r2.md](_scratch/reading-due-diligence/gaps-r2.md). Scripts: [scripts/](_scratch/reading-due-diligence/scripts/); the synthesis arithmetic is [synthesis_numbers.py](_scratch/reading-due-diligence/scripts/synthesis_numbers.py).

## 0. Findings in one paragraph

Researchers cite papers they have read only as an abstract. In 38 researcher runs, 61 of 256 newly cited papers (24 %,
Wilson 95 % [19, 29]) had any full-text read in the same run, 47 % at most if every id-less PDF read is credited, and
2 of 36 in this repository; a full-text-read paper got a median of 2 sections. Auditors re-read less: 28 of 35 runs read
no single section (VERIFIED, §2). The gate does not see most of this. On main, cite-check parses 135 sourced paper
claims out of 309 arXiv/DOI links, only 7 have a quote it found in the full text, and only 4 pass every strict rule:
the #512 quote rule is strict only on touched lines, a label split off at `;` and an empty classifier context let claims
through, and 80 body links carry no label at all, 66 of them next to a number (VERIFIED, §2.3). Of 15 merged claims
sampled and checked in the full text, 4 are not fully supported (27 %, [11, 52]; 3 if the arguable grep case is
counted supported): a wrong N from mixing study phases, a statistic answering a different conditional, an abstract
generalisation the results reverse for half the programmatic cases, and numbers a newer paper version withdraws; none
is invented (BELIEVED, one rater). The literature agrees on the failure
and its fixes: misattribution is a real source cited for what it does not say; a deterministic quote-in-section check
catches what LLM judges miss (in 92 % of one judge's misses on hard, quote-bearing legal citations the quote was absent
from the cited page); LLM entailment judges are flaggers, not gates (60-80 % of one verifier's flags are called
supported by another); per-paper extraction checked by a second reader has the best effect evidence (9.0 % vs 11.0 %
items in error, N = 9,341, the gain in minor errors), its residual errors are omissions, and what raised recall most
was naming the specific outcomes to extract (+14.8), not a generic field list; instructions and self-attested checklists whose answers nothing uses do not move behaviour (§3). A blind pilot of the
current auditor on a note with 9 planted errors caught 7 (78 %, [45, 94]) with 0 of 12 false alarms, but only 5 at
Blocking severity, and both misses were coverage, a paper never fetched and a claim held after one section (§4.3).
After #742 made a wrong number, N, population, condition or version Blocking, a rerun on 2 notes caught 17 of 18 plants
at Blocking (94 %, [74, 99]) with 0 of 24 primary false alarms on controls, and its Blocking findings on unscored claims were
real errors already on main (§4.3.1). So
**the gap is behaviour and gate coverage, not tooling**. Ranked (§6): (1) make cite-check see every paper claim (#725,
code only); (2) make the auditor block on a wrong number, N, population, condition or version and hold a numeric claim
only after reading its body section, re-measured by a planted-error rerun on 2 notes (#726); (3) pin arXiv versions
(#701, 0 extra API calls); (4) backfill the 135 claims with the strict rule after (1), about 280 k tokens
(#556-#567, #597-#599, #732); (5) the researcher names, before reading, the exact values the claim needs (outcome-specific extraction),
judged against a generic named-field baseline and by the re-measured read share (#727); (6) extraction cards with a blind second reader, adopted only if they beat the auditor on the pilot (#728; not adopted: the bar is not shown under the protocol, and cards cost 1.6-7.0 times as much with false alarms from card omissions, §4.4.2);
(7) read receipts last, as a note (#729; it stays a note: 19 % of section notes were false over 13 runs, §4.2.2). After #741 the
in-run full-text share of newly cited papers rose to 59 % [52, 65] over 25 runs, at a median of 1 section a paper
(§2.1.1; the rise is not attributable to #741 alone). No PDF parser joins devkit's core (#730 measures whether one should).

## 1. Question and scope

How do agents in a harness-run repository find the full text, read the section a claim rests on, understand the
method, numbers and limitations, and leave proof of it, instead of paraphrasing abstracts? Which mechanisms close
which failure, at what cost? The decision it serves is which changes to make to `dev lit`, cite-check, the
`harness-ops:researcher` and `harness-ops:research-auditor` agents and the research skill, in what order
([QUESTION.md](_scratch/reading-due-diligence/QUESTION.md)). Paywalled access ([tdm-compliance.md](tdm-compliance.md))
and search recall ([lit-search-quality.md](lit-search-quality.md)) are out of scope.

Method: round 1 measured today's behaviour (local transcripts of 68 researcher and 35 auditor runs across 5 projects,
counts only, other projects anonymised), read the literature, and made the case against more enforcement. Round 2
answered the three gaps round 1 left ([gaps-r1.md](_scratch/reading-due-diligence/gaps-r1.md)): proof of reading
(G1), a blind planted-error audit pilot (G2), and extraction cards (G3). It stopped after round 2 because every open
question left is the measurement of a mechanism that does not exist yet ([gaps-r2.md](_scratch/reading-due-diligence/gaps-r2.md)).

## 2. How harness researchers read today (DONE WHEN 1)

### 2.1 Researchers: full text vs abstract, from transcripts

A paper is *newly cited* when its arXiv id or DOI becomes a link target in a Write or Edit to `docs/research/*.md` and
was not already in a note the run read. A *full-text read* is a section read (`dev lit read --section`,
`read_paper_section`, `get_paper_latex_section`), a passage search, a whole download of 2,000 characters or more, a
WebFetch of a PDF or arXiv HTML page, or `pdftotext` (VERIFIED, [transcripts.py](_scratch/reading-due-diligence/scripts/transcripts.py)).

| Slice | Runs | Newly cited | Full text in-run | Abstract or metadata only | No read in-run | Upper bound (id-less full reads credited) |
|---|---|---|---|---|---|---|
| All | 38 | 256 | 61 (24 % [19, 29]) | 179 (70 %) | 16 (6 %) | 120 (47 % [41, 53]) |
| Before #512 (start < 2026-11-20) | 32 | 225 | 57 (25 %) | 153 (68 %) | 15 (7 %) | 107 (48 %) |
| After #512 | 6 | 31 | 4 (13 %) | 26 (84 %) | 1 (3 %) | 13 (42 %) |
| This repository only | 8 | 36 | 2 (6 % [2, 18]) | 34 (94 %) | 0 | 2 (6 %) |

- Depth: a full-text-read cited paper got a median of 2 distinct sections or passages (max 6); 29 of 61 got exactly
  one. 18 of 38 runs read no cited paper in full, 4 read every one (VERIFIED, same script).
- Channels over all 68 runs: 390 WebFetch calls to non-PDF pages, 117 abstract calls, 96 `dev lit get`, 129 passage
  searches, 59 section reads, 53 `pdftotext`, 48 PDF fetches, 33 outlines; 24 of 68 runs made no full-text call
  (VERIFIED). A WebFetch of a PDF returns a small model's answer, median 931 characters, so it never backs a section
  read (VERIFIED, [cost.py](_scratch/reading-due-diligence/scripts/cost.py)). For 4 of the 61 full-text-read papers
  that WebFetch answer was the only full-text read; without them the share is 57 of 256 (22 % [18, 28]) (VERIFIED,
  [transcripts.py](_scratch/reading-due-diligence/scripts/transcripts.py), [synthesis_numbers.py](_scratch/reading-due-diligence/scripts/synthesis_numbers.py)).
  Passage searches also count as full-text reads here though they return about 4 kB around a hit, so the 24 % is
  generous about what "read" means.
- Caveat: a paper read in an earlier run (round mode, the lead) counts as not read; the after-#512 slice is 6 runs,
  mostly in projects that pin older harness versions (ASSUMED). So the 24 % undercounts papers read in an earlier run
  and overcounts real section reads (above); 47 % is an upper bound for in-run reads, not for "ever read".
- Section locators are mostly unearned: in a claim-level replay, 0 of 18 claims located at a section, table or page had
  that section served before writing; only 20 of 186 claims (11 %) followed a read that served the paper's own text
  (VERIFIED, [receipts_replay.py](_scratch/reading-due-diligence/scripts/receipts_replay.py)).

#### 2.1.1 Re-measured after #741 (#727)

The same measure, over the researcher runs that started after #741 merged (2026-11-30T23:32Z) and ended before
2026-12-01T18:00Z: 47 runs in 3 projects (23 here, 13 and 11 in two others), 25 of which newly cited a paper (VERIFIED,
[remeasure.py](_scratch/reading-due-diligence/scripts/remeasure.py), output
[remeasure_2026-12-01.txt](_scratch/reading-due-diligence/scripts/remeasure_2026-12-01.txt)). It imports
transcripts.py unchanged. It adds `dev lit read --find` and `--page` as kinds of their own, and both variants are shown.

| Slice | Runs | Newly cited | Full text in-run (Wilson 95 %) | Abstract or metadata only | No read in-run | Exactly one section or passage, of full-text-read papers |
|---|---|---|---|---|---|---|
| r1 baseline, all (§2.1) | 38 | 256 | 61 (24 % [19, 29]) | 179 (70 %) | 16 (6 %) | 29 of 61 (48 %); median 2 |
| After #741, all | 25 | 203 | 119 (59 % [52, 65]) | 70 (34 %) | 8 (4 %) | 69 of 119 (58 % [49, 66]); median 1, mean 1.76, max 7 |
| After #741, this repository | 13 | 57 | 41 (72 % [59, 82]) | 13 (23 %) | 1 (2 %) | 27 of 41; median 1 |
| After #741, other project P1 | 10 | 141 | 74 (52 % [44, 61]) | 57 (40 %) | 6 (4 %) | 42 of 74; median 1 |
| After #741, other project P2 | 2 | 5 | 4 (80 % [38, 96]) | 0 | 1 | 0 of 4; median 3 |
| After #741, issue mode | 21 | 174 | 90 (52 % [44, 59]) | 70 (40 %) | 8 (5 %) | 50 of 90; median 1 |
| After #741, round mode | 4 | 29 | 29 (100 % [88, 100]) | 0 | 0 | 19 of 29; median 1 |

- The in-run full-text share rose from 24 % to 59 %, +35 points (Newcombe 95 % [+26, +43]). Papers within a run are
  not independent, so a run-clustered bootstrap (10,000 resamples of the 25 runs) gives the wider interval [37, 85].
  Its lower bound still clears r1's upper bound of 29 %. No full-text read in the window was a WebFetch answer alone,
  and crediting id-less full-text reads raises the share to at most 64 % (VERIFIED, same script).
- Every one of the 47 runs made a full-text call (median 17 a run), against 24 of 68 runs with none in r1. 15 of the 25
  citing runs read every paper they newly cited in full text; 1 read none (VERIFIED).
- Depth did not rise. A full-text-read paper got a median of 1 distinct section or passage, against 2 in r1, and 58 %
  got exactly one, against 48 % (VERIFIED). More papers get one section read; the reading per paper is no deeper.
- `--find` was called 0 times and `--page` 56 times; counting them as full-text reads changes no number above
  (VERIFIED).
- Attribution is not identifiable. The window also holds #742 (the auditor blocks on a wrong number and reads before
  it holds), the quote backfills (#556-#567, #597-#599, #732), lead prompts that ask for quotes, and #512's quote rule
  on every touched line. Any of these could move the share, and the runs are not randomised against #741's wording.
  So "#741's wording raised the read share" is BELIEVED at most; "the share rose after #741" is VERIFIED.
- Which harness the runs had: none had v0.1.22. This repository's runs load the plugin from its main checkout
  (BELIEVED: the plugin registry lists 0.1.20 here, which lacks #741's text, yet the measuring run's own instructions
  carry it). That checkout pulled #741 at 2026-11-30T23:40Z, before this repository's first run in the window, #851's
  PDF numbering at 2026-12-01T15:29Z and v0.1.22 at 15:51Z; no run here started after 15:29Z. P1 pins v0.1.21, with
  #741 and without #851 or #862's `--find`. P2 had v0.1.21's plugin (it logged receipts from 06:11Z) until v0.1.22's
  install at 16:48Z, after all its runs started (VERIFIED from the plugin registry, the main branch's reflog and the
  tag dates). So v0.1.22's PDF-numbering and `--find` changes are not measured here; the 0 `--find` calls agree.
- Most of P2's 11 runs backfilled quotes on papers their notes already cited, so only 2 of them newly cite a paper and
  P2 adds little to the measure.

### 2.2 Auditors

All 35 auditor runs ran cite-check; 15 made no full-text call and 28 made no section-level call (80 % [64, 90]); their
full reads were whole PDFs through `pdftotext` (VERIFIED, [transcripts.py](_scratch/reading-due-diligence/scripts/transcripts.py)).
These runs predate #702, which made the auditor audit every numeric and table claim in full; §4.3 measures the
post-#702 auditor.

### 2.3 Merged notes: what the gate sees

| Over the 135 sourced paper claims cite-check parses on main (22 notes) | Count |
|---|---|
| Verbatim quote present | 30 (22 %) |
| Locator is `abstract` | 62 (46 %), 35 of them numeric |
| Locator is a section, table or page | 9 (7 %) |
| Quote looked up and found in the full text | 7 (5 % [3, 10]) |
| Passes every strict `--all` rule | 4 (3 % [1, 7]) |

(VERIFIED, [merged_notes.py](_scratch/reading-due-diligence/scripts/merged_notes.py), [backfill.py](_scratch/reading-due-diligence/scripts/backfill.py),
[citecheck_all_strict_2026-11-30.txt](_scratch/reading-due-diligence/scripts/citecheck_all_strict_2026-11-30.txt)).
The default cite-check reports 0 problems on main because every finding sits on an untouched line, where the #512 rule
only notes. Strict `--all` gives 260 problems; 236 of them (91 %) are missing form (no `against:` line 131, no quote
105), and 0 is a quote not found in its source (VERIFIED, same output).

Why 135 claims for 309 arXiv/DOI link occurrences (VERIFIED, [link_gap.py](_scratch/reading-due-diligence/scripts/link_gap.py)):
90 are bibliography entries (correctly skipped), 4 are labelled VERIFIED or BELIEVED, and **80 are body links with no
label in their segment, 66 preceded by a number**: claims that escape every quote rule. Seven of them are a parser bug:
a citation parenthesis whose locator is followed by `;` and then the label splits at the `;`, and the label lands in a
segment of its own.
Separately, `Claim.kind()` reads only the text before the citation's parenthesis; when the link opens the sentence that
text is empty, so 14 parsed claims, all holding a number and 9 located at the abstract, are classed "plain" and the
numeric-on-abstract rule never fires (VERIFIED, [backfill.py](_scratch/reading-due-diligence/scripts/backfill.py)).

In transcripts the quote rule has barely run on researcher work: 272 cite-check runs in 62 researcher runs printed 0
"quote not found", 0 "wrong section" and 0 "locator not in outline" failures (VERIFIED, [transcripts.py](_scratch/reading-due-diligence/scripts/transcripts.py)),
so how researchers resolve a failed quote (re-read, reword or tag `abstract-only`) cannot be measured yet.

### 2.4 Fidelity: 15 merged claims against the full text

A seeded sample (`random.Random(708)`, 15 claims) was checked against the sections that hold each number
(VERIFIED for the counts; each verdict is one rater's judgement, BELIEVED). 11 are supported, 5 of which omit a
limitation or effect size the paper states (45 % [21, 72]). 4 are not fully supported:

- **Wrong N, phases mixed** (architecture-consolidation.md:33, "an RCT with 151 participants"): 151 is both phases, and the RCT is Phase 2, "our realized sample size of 75 Phase 2 participants yields 80% power only for relatively large standardized mean differences" (SOURCED, [Echoes of AI: Investigating the Downstream Effects of AI Assistants on Software Maintainability](https://arxiv.org/abs/2507.00788), Borg et al. 2025, §6.4) `single-source`
  against: "AI assistant code maintainability controlled experiment downstream evolution" → only the same study's journal version (Empirical Software Engineering 2026); no replication
- **Different conditional** (decision-records-and-drift.md:186, "97% same-revision comment changes"): the note needs P(doc fixed given code invalidated it), but the paper measures P(same revision given a comment changed), "97% of comment changes are done in the same revision as the associated source code change" (SOURCED, [Do Code and Comments Co-Evolve? On the Relation between Source Code and Comment Changes](https://doi.org/10.1109/wcre.2007.21), Fluri et al. 2007, p. 1) `single-source`
  against: "code comment inconsistency co-evolution empirical" → a line of comment-inconsistency detectors (titles only, not read); none reports the note's conditional
- **Abstract generalisation reversed in the results** ([semantic-code-search.md](semantic-code-search.md) §3.6, grep "generally more accurate" before #732 corrected it): grep wins only with inline results, "Programmatic delivery reshuffles the comparison: programmatic vector exceeds programmatic grep on five of ten harness" (SOURCED, [Is Grep All You Need? How Agent Harnesses Reshape Agentic Search](https://arxiv.org/abs/2605.15184), Sen et al. 2026, §4.1.3) `single-source`
  against: "programmatic" → in the paper's full text, the 5-of-10 reversal above; inline grep 83.6-93.1 % against vector 62.9-83.6 % supports the inline half
  This verdict is arguable: grep wins 15 of the 20 pairs (10 of 10 inline, 5 of 10 programmatic), and the merged line
  already says the tool-result style mattered as much as the retriever. Counted as supported, the sample gives 3 of 15
  (20 % [7, 45]) instead of 4 of 15 (BELIEVED, one rater).
- **Superseded version** (software-discovery.md:68, "4.62% to 6.10%", "127"): the current version withdraws both numbers, "The universal set fell from the 127 names reported earlier to 104" (SOURCED, [The Range Shrinks, the Threat Remains: Re-evaluating LLM Package Hallucinations on the 2026 Frontier-Model Cohort](https://arxiv.org/abs/2605.17062), Churilov 2026, §7) `single-source`
  against: "4.62" → in the current full text, only in §7's list of withdrawn earlier values

The last claim was right when written: v3 (2026-08-09) carried both numbers, v4 (2026-11-09) withdrew them (VERIFIED,
[version_drift.py](_scratch/reading-due-diligence/scripts/version_drift.py) and the arXiv version list). 0 of 15
sampled claims had an invented number or a paper contradicting it outright (upper bound about 20 %). Every failure is
lost context from stopping at the abstract or one passage (BELIEVED). The four corrections are posted on #557, #559,
#565 and in #732.

### 2.5 Failure taxonomy

| # | Failure | Count | Where | Label |
|---|---|---|---|---|
| F1 | Cited from the abstract or metadata only | 179 of 256 newly cited (70 %) | transcripts | VERIFIED |
| F2 | Cited with no read in the run | 16 of 256 | transcripts | VERIFIED |
| F3 | Full text read, one passage only | 29 of 61 | transcripts | VERIFIED |
| F4 | Auditor read no single section | 28 of 35 runs | transcripts | VERIFIED |
| F5-F8 | No quote; abstract locator; bad locator; grandfathered, never checked | 105, 62, 13, 128 of 135 | notes | VERIFIED |
| F9 | Invisible to the quote rule (unlabelled link, other host) | 80 body links; 16 links on other hosts | notes | VERIFIED |
| F10 | Wrong N or population | 1 of 15 | sample | BELIEVED |
| F11 | Statistic answers a different conditional | 1 of 15 | sample | BELIEVED |
| F12 | Abstract generalisation the results qualify or reverse | 1 of 15 | sample | BELIEVED |
| F13 | Superseded paper version | 1 of 15 | sample | BELIEVED |
| F14 | Correct but shallow (limitation or effect size left out) | 5 of 11 supported | sample | BELIEVED |

(r1 §5.) F1-F9 are process failures the transcripts and the gate show; F10-F14 are what they produce.

## 3. What the literature says (DONE WHEN 2)

All studies below were read in the cited section through `dev lit read` or the arxiv MCP unless tagged. They are on
deep-research agents, legal citations, clinical systematic reviews and closed-book QA; none measures an agent writing
research notes from scientific papers end to end, so transfer to this harness is ASSUMED throughout.

### 3.1 How often LLM research agents misattribute

- Errors concentrate where several sources are synthesised: in three open-source deep-research systems, agents that compress one document had 0.9-14.9 % faithfulness or citation mistakes, while the researcher agents that synthesise several had 46.6-70.8 % (in the same table orchestrators ran 16.8-92.5 %, the reporter 61.6 % and one multi-document searcher 62.0 %), "The clear exceptions are the searcher components that compress one document at a time" (SOURCED, [Who is the Agent to Blame? Localizing Faithfulness and Citation Mistakes in Agentic Deep Research](https://arxiv.org/abs/2608.24306), Hirsch et al. 2026, §5.2) `single-source`
  against: "deep research agent citation errors single document summarization multi-document synthesis" → no contrary result in the first 6; one paper measures the per-agent split
- Retrieval nearly removes fabricated references: a URL check with a correction loop took broken citations from 4.9-16.0 % to 0.1-0.8 %, "All three models achieve near-zero confirmed-broken citations in their final responses" (SOURCED, [Detecting and Correcting Reference Hallucinations in Commercial LLMs and Deep Research Agents](https://arxiv.org/abs/2604.03173), Rao, Wong and Callison-Burch 2026, §5.1) `single-source`
  against: "citation URL hallucination deep research link validity" → no contrary result; existence says nothing about support, which is the failure F10-F13 show
- Surface checks stay green while factual support falls: "Critically, Link Works and Relevant Content remain above 92% at all search depths" (SOURCED, [Cited but Not Verified: Parsing and Evaluating Source Attribution in LLM Deep Research Agents](https://arxiv.org/abs/2605.06635), Onweller et al. 2026, §4.3) `single-source`
  against: "deep research agents citation factual accuracy evaluation" → no replication found; the judge is an LLM calibrated by human review (its §5)
- Breadth costs accuracy: fact-check accuracy fell from 80.0 % to 57.9 % for Claude Opus 4.6 and from 78.6 % to 16.7 % for GPT-5.4 as tool calls rose from 2 to 150, "Across both models, Fact Check accuracy drops approximately 42% on average from minimal" (SOURCED, [Cited but Not Verified: Parsing and Evaluating Source Attribution in LLM Deep Research Agents](https://arxiv.org/abs/2605.06635), Onweller et al. 2026, §4.3) `single-source`
  against: "search depth tool calls factual accuracy deep research" → no replication; it varies the number of searches, not reading depth per source, so it argues for fewer papers read deeper (BELIEVED)
- The human baseline is not zero: across 46 studies, 16.9 % (14.1-20.0) of quotations in medicine are wrong and 8.0 % major, "we found that one in every 6 quotations is incorrect, half of them in a major way and without improvement during the last 40 years" (SOURCED, [Systematic review and meta-analysis of quotation inaccuracy in medicine](https://doi.org/10.1186/s41073-025-00173-z), Baethge and Jergas 2025, Research Integrity and Peer Review, §Conclusion) `single-source`
  against: "quotation accuracy medical journal articles meta-analysis" → the authors' 2015 meta-analysis is the predecessor; restricted to its studies this one gets 17.0 %

### 3.2 Reading depth

- The prior can override the document: on 100 expert PDF tasks the best of 17 models passed 30.7 % and Claude Opus 4.8 24 %, on adversarially filtered items, and "Where the document and the training prior disagree, the prior tended to win" (SOURCED, [GDP.pdf: Benchmarking Grounded Multimodal Reasoning over Professional PDF Documents](https://arxiv.org/abs/2607.11192), Garre et al. 2026, §Prior knowledge overrides the document) `single-source`
  against: "long document understanding benchmark PDF charts tables 2026" → no contrary result; position-bias work (arXiv 2610.22807, abstract only) reports reasoning models nearly immune to mid-context loss, so the size of the effect on current models is open
- Quote-first writing halves checking time but does not prove the sentence around the quote: attribution held or rose on long-form QA (AIS 87.6 → 94.4), about 42 % of its unsupported sentences were partly supported with details drifting in from outside the quoted span (same section), and "assessing our paradigm’s attribution takes annotators roughly half the time compared to those of ALCE" (SOURCED, [Attribute First, then Generate: Locally-attributable Grounded Text Generation](https://arxiv.org/abs/2403.17104), Slobodkin et al. 2024, ACL, §5) `single-source`
  against: "fine-grained attribution highlights human verification time" → no contrary result in the first 6; Lee et al. 2026 (medRxiv, r2-extraction-cards.md §2) find quote-backed extraction 24.8 min faster per study, the same direction

### 3.3 Verification: string checks, judges, verifiers

- **A deterministic quote-in-section check catches what LLM judges miss.** Built from about 2,750 source legal citations (about 2,000 court-opinion and 750 brief citations, §3.1) with pinpoint pages changed within the same case, 14 verifier configurations caught 36.5-82.7 % of wrong pages, and among GPT-5's misses on the hard examples that carry a verbatim quote, 92 % had that quote absent from the cited page: "Among GPT-5 false negatives on these examples, the quoted text does not appear anywhere on the cited page" (SOURCED, [Is this Citation on Point?](https://arxiv.org/abs/2608.12571), Verma 2026, §6.1) `single-source`
  against: "LLM fails to detect fabricated quotation citation verification" → no contrary result; legal text, not scientific papers
- **LLM entailment judges separate well but disagree on what to flag.** The three verifiers with continuous scores reached ROC-AUC 0.87-0.90 on SciFact (two more are binary), the unsupported rate on the same outputs ranged from about 3 % to 14-18 % by verifier alone (§5.3), and "60 to 80% of the citations one verifier flags, another calls supported" (SOURCED, [Evaluating and Guarding Citation Faithfulness in Agentic Scientific Synthesis](https://arxiv.org/abs/2607.20527), Goo et al. 2026, §5.4) `single-source`
  against: "LLM attribution verifier agreement with human labels citation support" → no contrary result on separation; HALLMARK 2026 (abstract) reports the same order-of-magnitude spread in false-positive rates
- **The hard case is the on-topic miscitation**, what a skimming researcher produces; a threshold calibrated on easy distractors caught 37 % of them: "Genuinely mis-cited claims are harder, because the cited passage is on topic but does not support the specific claim" (SOURCED, [Evaluating and Guarding Citation Faithfulness in Agentic Scientific Synthesis](https://arxiv.org/abs/2607.20527), Goo et al. 2026, §5.5) `single-source`
  against: "LLM judge citation factual support false negative strictness" → a rubric-judge benchmark (Leung et al. 2026, §5.3) finds synthetic edits rejected 86-100 % of the time; synthetic edits are easier than natural miscitations, so it is an optimistic bound
- **Fine-grained numbers are where judges fail.** Zero-shot GPT-4 reached 77.5-84.3 macro-F1 out of distribution on AttributionBench, 66 % of sampled evaluator errors were insensitivity to fine-grained information (§5), and "simply scaling up and fine-tuning models on ID data isn’t the solution to producing a strong attribution evaluator model for practical use" (SOURCED, [AttributionBench: How Hard is Automatic Attribution Evaluation?](https://arxiv.org/abs/2402.15089), Li et al. 2024, Findings of ACL, §4.1) `single-source`
  against: "LLM attribution evaluation accuracy 2026 frontier models" → no newer benchmark read; 2024 models, today's error is probably lower (ASSUMED)
- **A verifier that sees the claim confirms it; open questions beat yes/no.** Chain-of-verification in its factor+revise form raised biography FactScore from 55.9 to 71.4, the factored variant (verifier blind to the draft) beat the joint one (63.7 vs 60.8), and "we find the model tends to agree with facts in a yes/no question format whether they are right or wrong" (SOURCED, [Chain-of-Verification Reduces Hallucination in Large Language Models](https://arxiv.org/abs/2309.11495), Dhuliawala et al. 2024, ACL Findings, §4.3) `single-source`
  against: "chain-of-verification no improvement retrieval-augmented hallucination" → no failed replication found; closed-book tasks only, never tested on cited reading
- **Debate** did not reliably beat a single agent across seven QA benchmarks (SOURCED via [r2-literature-mechanisms.md](_scratch/reading-due-diligence/r2-literature-mechanisms.md) §3.7, Smit et al. 2024, ICML; contrary: Du et al. 2024 claim gains, results not read).

### 3.4 Per-paper extraction

- **Human-verified LLM extraction beats human-only, slightly.** In six ongoing AHRQ reviews (63 studies, 9,341 items, blinded adjudication), items in error were 9.0 % (95 % CI 8.4-9.6) with Claude plus one human verifier against 11.0 % (10.4-11.7) for two humans, at a median 84 vs 125 minutes per study; the gain is in minor errors, since major errors were 2.5 % vs 2.7 % (difference -0.2 points, CI -0.7 to 0.3, VERIFIED arithmetic in [r2_effects.py](_scratch/reading-due-diligence/scripts/r2_effects.py)); "errors were identified by the adjudicated reference standard in 1,731 cases" (SOURCED, [Artificial Intelligence–Assisted Data Extraction With a Large Language Model: A Study Within Reviews](https://doi.org/10.7326/annals-25-00739), Gartlehner et al. 2025, Annals of Internal Medicine, Table 3; read in the medRxiv preprint) `single-source`
  against: "large language model data extraction systematic review error rate compared with human extractors" → no contrary result in the first 6; a 2024 BMJ EBM paper warns validation studies overstate real-world accuracy, which is why this prospective study is the one used
- **Omission is the dominant LLM extraction error**: 87.8 % of errors in a 58-trial benchmark "were missing fields. This strongly indicates that current methods and LLM combinations are still challenged" (SOURCED, [What Level of Automation is Good Enough? A Benchmark of Large Language Models for Meta-Analysis Data Extraction](https://arxiv.org/abs/2507.15152), Li, Mathrani and Susnjak 2026, Research Synthesis Methods, §3.3.1)
  against: "large language model data extraction omission missed data dominant error type" → Fan et al. 2026 (abstract-only) rank misallocation first (57.1 %) and omission second (23.2 %): the order depends on the taxonomy, and both are lost context, not invention
- The prospective study agrees, with fabrication at 0.8 % vs 0.5 % of items: "The most common errors for both approaches were missed data" (SOURCED, [AI-Assisted Data Extraction with a Large Language Model: A Study Within Reviews](https://doi.org/10.1101/2025.03.20.25324350), Gartlehner et al. 2025, medRxiv, §Results)
  against: "LLM data extraction error types missed misallocated fabricated" → Lee et al. 2026 (Table 6) also rank missed or omitted data first in both arms
- **What helps is naming the targets, not self-review or a generic field list**: the baseline prompt (EXT, Step 2a, Appendix A) is already a generic named-field schema (design, sample size per group, participants, outcomes with statistics, source section), self-reflection on top of it gained +1.8 recall and +0.1 precision (same section), and the variant that tells the model which outcomes to find for each meta-analysis (Step 2d, Appendix B.3) gained most, "Customised EXT delivered the biggest recall increase, with an average gain of 14.8% across data categories and models" (SOURCED, [What Level of Automation is Good Enough? A Benchmark of Large Language Models for Meta-Analysis Data Extraction](https://arxiv.org/abs/2507.15152), Li, Mathrani and Susnjak 2026, §3.1.1) `single-source`
  against: "self-reflection self-correction LLM information extraction recall improvement" → LA-RL (arXiv 2607.23420, abstract only) also reports that free-form self-reflection rarely corrects structured extraction
- **Agreement is not proof**: two different models agreed on 342 of 384 fields and 27 of those (7.9 %) were still wrong (VERIFIED arithmetic in [r2_effects.py](_scratch/reading-due-diligence/scripts/r2_effects.py)), though "When considering both models together, at least one model generated a fully correct extraction for 365" fields (SOURCED, [Automated data extraction for systematic reviews using GPT‐5.2 and Google Gemini Pro 3: A dual‐large language model approach in orthopaedic research](https://doi.org/10.1002/ksa.70412), Vivekanantha et al. 2026, KSSTA, Table 1) `single-source`
  against: "two large language models concordance data extraction errors both wrong" → Khan et al. 2025 (next line) find 6 % of blind agreements wrong, the same order; N = 8 studies
- **Seeing the other answer makes agreement worse**: after cross-critique about 24 % of converged answers stay wrong against 6 % of blind agreements (VERIFIED arithmetic, r2-extraction-cards.md §2), from "concordant responses upon cross-critique with a mean accuracy of 0.76" (SOURCED, [Collaborative large language models for automated data extraction in living systematic reviews](https://doi.org/10.1093/jamia/ocae325), Khan et al. 2025, JAMIA, §Results) `single-source`
  against: "two large language models concordance data extraction errors both wrong" → the between-setting meta-analysis (its §4.4) warns that agreement between systems sharing assumptions does not establish validity
- **Reruns err in different places**, which is why a second blind pass finds new errors: "the errors occurred in different data elements in five out of six cases" (SOURCED, [From promise to practice: challenges and pitfalls in the evaluation of large language models for data extraction in evidence synthesis](https://doi.org/10.1136/bmjebm-2024-113199), Gartlehner et al. 2024, BMJ Evidence-Based Medicine, §Test-retest reliability) `single-source`
  against: "LLM extraction test-retest reproducibility repeated runs" → not searched beyond this round; N = 6 errors

### 3.5 The case against more enforcement

- **Self-attested checklists whose answers nothing uses do not move behaviour** (an LLM checklist answered item by item against its own output does, modestly: §3.6). IICARus randomised 1,689 manuscripts to a requested ARRIVE checklist or standard handling; full compliance was 0 in both arms, and the authors conclude "Editorial checks of compliance and further measures to mandate checklist completion may be required" (SOURCED, [A randomised controlled trial of an Intervention to Improve Compliance with the ARRIVE guidelines (IICARus)](https://doi.org/10.1186/s41073-019-0069-3), Hair et al. 2019, Research Integrity and Peer Review, §Conclusions) `single-source`
  against: "mandated reporting checklist improved compliance Nature journals" → the paper cites a Nature-journals change that did improve reporting when editors checked compliance; not fetched. The case is against self-attestation, not against checks of the source
- **Accuracy instructions can backfire.** In 4,900 summaries across 10 models (Claude 3.5 and 3.7 Sonnet overgeneralised least), "Since prompts that included direct requests to avoid inaccuracy increased algorithmic overgeneralizations, users may wish to refrain from such phrasing when prompting LLMs for scientific text summaries" (SOURCED, [Generalization bias in large language model summarization of scientific research](https://arxiv.org/abs/2504.00025), Peters and Chin-Yee 2025, Royal Society Open Science, §4) `single-source`
  against: "LLM summaries overgeneralize scientific findings mitigation" → no failed replication in the first 6; models up to early 2025
- **A matching quote does not prove the reading.** With a no-planting control, post-rationalised citations are 2.9-14.8 % across four datasets: "On the Wikipedia-based datasets that rate means roughly one cited sentence in seven points at a passage whose only tie to the claim is four words we pasted in." (SOURCED, [Attributable Post-Rationalization in RAG Citations: A Controlled Reproduction and an RLVR Comparison](https://arxiv.org/abs/2609.23053), Khan and Bhuyan 2026, §5.2)
  against: "post-rationalization citation faithfulness replication" → the original study (Wallat et al. 2024, ICTIR 2025, §5) reports 55-57 % raw; two independent studies agree the effect exists and disagree on size; the controlled figure is taken
- **A read log is attestation, not correctness.** A provenance survey ranks self-reported citations as the weakest evidence and warns elsewhere (§7.6) that attestation is not correctness: "Declared edges are agent self-reports, such as a generated citation, and are the weakest" (SOURCED, [From Agent Traces to Trust: A Survey of Evidence Tracing and Execution Provenance in LLM Agents](https://arxiv.org/abs/2606.04990), Wang et al. 2026, TMLR, §2.1) `single-source`
  against: "LLM cites passage it did not retrieve unsupported citation context attribution trace" → no study that gates citations on an instrumented read log; nothing contradicts the survey

### 3.6 Checklists for LLMs: TICK/STICK read in full (#740)

TICK/STICK (a NeurIPS 2024 workshop paper, LanGame, per [ML Anthology](https://mlanthology.org/neuripsw/2024/cook2024neuripsw-ticking)) was read in full: arXiv v1
HTML sections 1, 3, 4, 5.2, Limitations, Appendices B.2, C, G.1, G.6 and H.4, and Tables 1, 4 and 5 from the LaTeX
source. Furuhashi et al. 2025 was read in §3.2, 4.1, 4.3, 5.1, 5.2, 6.1, 6.5, 7 and Appendix A.3; Rubrics as Rewards in
§4.4, 5 (Results), 9, Appendix A.5, Tables 1-3 and the Figure 2 caption. Search coverage for #740: `discovery 2026-12-01: OK, partial (s2 down; openalex answered)` on all 3 searches. The
arithmetic is in [tick_numbers.py](_scratch/reading-due-diligence/scripts/tick_numbers.py) ([output](_scratch/reading-due-diligence/scripts/tick_numbers_2026-12-01.txt)).

- **What a TICK checklist is.** Each instruction gets its own list of 2 to 8 questions, generated by the model from
  that instruction alone (prompt G.1), and each item is answered YES or NO with chain-of-thought: "For a given instruction, we seek to generate a checklist, i.e. a list of YES/NO questions that each ask about a different requirement of the instruction." (SOURCED, [TICKing All the Boxes: Generated Checklists Improve LLM Evaluation and Generation](https://arxiv.org/abs/2410.03608), Cook et al. 2024, NeurIPS 2024 workshop, §3.1.1) `single-source`
  against: "are checklists really useful for automatic evaluation of generative tasks" → Furuhashi et al. 2025 reuse this prompt as their "Ticking" policy (below); nobody describes the method differently
- **The judging gain is 5.8 points; answering and aggregating the items accounts for 3.5 of them.** On an internal
  set of 612 instructions, with GPT-4o as judge and response pairs from three models, exact agreement with the human
  preference label was 46.4 % for direct 1-5 scoring, 48.7 % with the checklist in the prompt but neither answered
  item by item nor aggregated into a pass rate (check-then-score), and 52.2 % for TICK: the list in the prompt gave 2.3
  of the 5.8 points, 40 % as a point estimate (VERIFIED arithmetic on Table 4, [tick_numbers.py](_scratch/reading-due-diligence/scripts/tick_numbers.py)). The authors' reading is "However, the fact that Check-the-Score still lags behind TICK provides evidence that explicitly answering and aggregating checklist answers is necessary to fully utilise checklists." (SOURCED, [TICKing All the Boxes: Generated Checklists Improve LLM Evaluation and Generation](https://arxiv.org/abs/2410.03608), Cook et al. 2024, NeurIPS 2024 workshop, §3.2.2) `single-source`
  against: "checklist LLM judge no significant improvement direct scoring" → the paper reports no interval and no test ("significant" is used without one). Its WPLD definition says "N is the number of instructions", so N is up to 612 pairs; a 5.8-point gap clears 1.96 standard errors with independent arms at 569 pairs per method (VERIFIED, [tick_numbers.py](_scratch/reading-due-diligence/scripts/tick_numbers.py)), and a paired test needs fewer, so TICK's gain is plausibly real but at the edge; the 2.3-point step to check-then-score is within noise, which makes the 40/60 split a point estimate only. Furuhashi et al. 2025 (below) corroborate the pairwise gain for GPT-4o
- **Self-refinement: gains on instruction following over four rounds, a single round on verifiable tasks, larger on
  the weaker model.** On InFoBench and WildBench, Command-R+ refined with STICK for four iterations: "STICK significantly improves responses across multiple iterations of self-refinement, and is considerably more effective than Self-Refine." (SOURCED, [TICKing All the Boxes: Generated Checklists Improve LLM Evaluation and Generation](https://arxiv.org/abs/2410.03608), Cook et al. 2024, NeurIPS 2024 workshop, §4.1), +6.5 and +7.1 points, with quality starting "to plateau or even regress" by the fourth iteration (same section). On LiveBench, where answers are checked against ground truth, "We find that responses improve with a single iteration of STICK, but start to degrade thereafter." (SOURCED, same paper, §4.1). The abstract's +7.8 is one LiveBench cell, Command-R+ on reasoning; GPT-4o gained 0.0 there and 0.8 overall, both models gained most on instruction following (+6.2 and +2.9) and both lost 0.5 on language (VERIFIED arithmetic on Table 1): "STICK refinements enable Command-R+ to achieve a 3.8% improvement and GPT-4o to gain 0.8%, whereas vanilla Self-Refine leads to substantial degradation" (SOURCED, same paper, §1) `single-source`
  against: "checklist feedback self-refinement LLM no improvement replication" → no replication of STICK self-refinement among the first 8 results; one run per cell, no seeds reported. The paper's own text says best-of-8 gained "+5.3%" on WildBench (§4.2) where Table 5 gives 71.2 − 64.9 = 6.3, as the abstract does (VERIFIED, [tick_numbers.py](_scratch/reading-due-diligence/scripts/tick_numbers.py)); the table is taken
- **The authors exclude the setting closest to a researcher's read.** "Checklist evaluations do not present an advantage in all settings, especially given the additional inference cost of generating the checklist. For example, basic knowledge retrieval is best evaluated as simply correct or incorrect." (SOURCED, [TICKing All the Boxes: Generated Checklists Improve LLM Evaluation and Generation](https://arxiv.org/abs/2410.03608), Cook et al. 2024, NeurIPS 2024 workshop, §Limitations and Future Work) `single-source`
  against: "LLM generated checklist evaluation factual correctness" → nothing read tests checklists on extracting values from a source; Appendix H.4's case is the nearest: Command-R+ "hallucinated having visited the webpages", GPT-4o's checklist presumed the pages had been read, and one human annotator answered 9 of 10 items YES. The filled list did not raise the score (2 of 5, and low from every annotator), so the authors conclude humans are robust to a misleading checklist; the lesson for an LLM reader, which has no such holistic check, is that an item presuming its answer exists can be filled (BELIEVED, inferred from one human case)
- **An independent test: in TICK's own setting it corroborates; elsewhere checklists help only sometimes.** Furuhashi
  et al. test *selective* checklist use (a checklist applied only when repeated judgements disagree, above a
  threshold k) with 6 generation policies and 8 judges, by bootstrap. In pairwise comparison (LLMBar, 885 human-labelled
  response pairs), the setting TICK measures, 20 of 48 model-policy cases differed significantly, and GPT-4o, TICK's
  judge, did for all 6 of 6 policies; in direct 1-5 scoring (InFoBench, 250 responses, Krippendorff's alpha) none did
  (§4.1, §5.1, Appendix A.3). The conclusion: "Our experiments show that checklists do not always improve evaluations" (SOURCED, [Are Checklists Really Useful for Automatic Evaluation of Generative Tasks?](https://doi.org/10.18653/v1/2025.emnlp-main.538), Furuhashi et al. 2025, EMNLP, §7). Their "Specify" policy, which adds that "checklist questions should be designed considering possible answers to the input" (§3.2), was GPT-4o's best in both settings (Tables 1 and 2): "Specify is useful because it produces checklists containing more detailed information, which helps clarify the evaluation criteria." (SOURCED, same paper, §5.2) `single-source`
  against: "instruction-specific checklist versus generic rubric LLM judge" → the next bullet agrees on direction; Furuhashi et al. find no policy best for every judge (§5.2), and 4 of 8 judges (Gemma-2-27B-it, Mistral-Small-24B-it, Ministral-8B-it, Llama-3.1-8B-it) show no significant difference with any policy (A.3)
- **Instance-specific beats generic, in one reward setting.** In RL fine-tuning on medicine and science, a fixed 4-item generic rubric (Appendix A.5) did worse than rubrics generated per prompt; the Predefined variant "underperforms because generic criteria miss prompt-specific requirements and common failure modes, producing misaligned reward signals." (SOURCED, [Rubrics as Rewards: Reinforcement Learning Beyond Verifiable Domains](https://arxiv.org/abs/2507.17746), Gunjal et al. 2025, arXiv, §5) `single-source`
  against: "generic rubric outperforms instance-specific rubric" → none found in the first 8; the Predefined scores are only in Figure 2's image, so no effect size is taken from this paper. A second source (RLCF, arXiv 2507.18624) is a follow-up, not yet read

**What this supports for researcher reads (BELIEVED).** Two things transfer. (1) Items derived from the specific
claim, not a fixed list: TICK's items come from each instruction, Furuhashi et al.'s best policy for GPT-4o was the most
specific one, and Rubrics as Rewards finds a generic list worse; this agrees with Li et al.'s +14.8 recall for naming
outcomes over a generic schema (§3.4). (2) Each item answered on its own and the answers used: listing the items without
answering and aggregating them gave about 40 % of TICK's gain (a point estimate). On repetition the evidence is split:
self-refinement kept gaining for four rounds on instruction following but only for one on verifiable tasks, the closer
case, so it argues neither for nor against a second pass. The YES/NO form does not transfer: TICK judges whether a
response meets a requirement, while a researcher extracts values (an N, a cell, a condition), which is the "basic
knowledge retrieval" setting the authors exclude, and Chain-of-Verification found yes/no verification questions draw
agreement whether the fact is right or wrong (§3.3). There is a tension here: Specify, the most specific policy, is
specific because its YES/NO items embed the expected answer ("Did the response simplify the derivative correctly to
4x + 5?", §6.5), which is the presumed-answer form CoVe and H.4 warn against. Specify supports specificity, not the
YES/NO form; for a reader that does not yet know the value, the specific form is an open question ("what N, for which
group?"). The rule shipped by #727 (`agents/researcher.md`: derive from the claim "the values it depends on, as open
questions; no fixed field list", quote each answer, and "unquoted values stay out") has both features and avoids the
presumed-answer form, so TICK gives no reason to change it; no build issue is filed. The evidence is indirect: none of
these studies measures reading a source (van der Kuil et al. 2026, a follow-up, is the closest), all are 2024-2025
models, and the gains shrink on the stronger model (GPT-4o +0.8 overall on LiveBench).

## 4. Mechanisms: which failure each closes, and at what cost (DONE WHEN 3)

### 4.1 Summary table

| Mechanism | Closes | Evidence (§) | Cost | Leaves open |
|---|---|---|---|---|
| cite-check coverage fixes (#725) | F5-F9 on 80 unlabelled links and 14 misclassified claims; forces a body-section quote on numeric claims, which catches F13 | VERIFIED, §2.3 | code only; 2 one-line fixes | F10, F11, F14, and F12 when the generalisation is quoted verbatim: left to #726 and #728 |
| Strict quote-in-section rule (exists, #512) applied by backfill | F5-F8, F13 (v3 phrases absent from v4 text) | literature §3.3 (92 % of judge misses); VERIFIED §2.4 | about 280 k tokens of tool output for 135 claims (§4.2) | a true quote used for the wrong claim (F10, F11) |
| Version note (#701) | F13 | VERIFIED §2.4 | 0 extra API calls | none for F13 |
| Auditor that re-reads the body section, wrong numbers Blocking (#726) | F4, F10-F12 | VERIFIED pilot §4.3: 7/9, 0/12 false alarms; after #742, 17/18 at Blocking, 0/24 primary false alarms (§4.3.1) | $1.56-2.55 a run at list prices; 39-68 tool calls, 6-11 min on 21 claims | controls held on the abstract alone (18 of 24); one-section reads |
| Outcome-specific reading in the researcher (#727): name the exact values the claim needs before reading | F1, F3, F14 (omission) | literature §3.4: +14.8 recall from naming the outcomes over a generic named-field baseline; instructions alone weak (§3.5) | prompt words | self-attested; transfer from clinical extraction ASSUMED |
| Extraction cards + blind reader (#728) | F10, F13 by check B; F11, F12, F14 only through the blind reader | pilot §4.4.2: pilot 1 (the valid run) 9/9 at Blocking, 1/12 false alarms, 37 auditor calls against 68; pilot 2 void; check B flagged 11 of 24 controls; the blind `--diff` detected no plant | $0.45 a card to write, $2.13 for two blind reads; card arm 1.6-7.0x the cardless total | not adopted: bar not shown; card omissions cause false alarms; check B noise |
| LLM entailment judge | flags on-topic miscitations | literature §3.3: 37 % catch at an easy threshold; flags disagree 60-80 % | a 3B local model suffices | not a gate |
| Read receipts (#729) | F2, F3 as evidence of a fetch; checkable text for 21 of 58 quotes on unfetchable papers | VERIFIED replay §4.2: 0 of r1's 4 errors | ~0.01 s a call, 0 context; 89 % of new claims refused under a hard rule | use of what was read (F10-F12) |
| Structured PDF parsers / vision page reads | wrong cells and math on PDF-only papers (#698) | via r3 §A; two hand probes | docling ~0.5 GB torch; vision 3-4.6 k tokens a page | rate unknown (#730) |
| Debate, "be accurate" prompts | nothing measured | literature §3.3, §3.5 | many calls; free | backfire |

### 4.2 Read receipts and the backfill (G1)

A plugin `PostToolUse` hook sees the tool's input and response inside subagents, with the agent's id and type: "Hooks
from settings files, managed policy settings, and plugins also run inside" subagents (SOURCED, [Hooks reference](https://code.claude.com/docs/en/hooks),
Anthropic, §Hook locations, via context7). A Python hook starts in about 0.01 s here and a hook that prints nothing
adds no context (VERIFIED for the start time, BELIEVED for context; [r2-proof-of-reading.md](_scratch/reading-due-diligence/r2-proof-of-reading.md) §1).
Replayed against the 68 researcher runs, receipts would have flagged 0 of r1's 4 wrong claims directly: one is a
correctly quoted sentence used for the wrong conditional, one was correct when written, one predates the window, and
the grep claim was an abstract read that today's classifier waves through (BELIEVED, from VERIFIED replay data). Their
friction under a hard rule is high: 166 of 186 replayed claims (89 % [84, 93]) had no served read of their paper, about
11 k extra context tokens a run, about 5 % of a median run's 209 k cache writes (BELIEVED estimate from VERIFIED inputs,
[cost.py](_scratch/reading-due-diligence/scripts/cost.py)). Where full text is reachable the quote check already acts as
a content receipt: 5 of 6 quotes no tool ever returned were not in the paper, against 2 of 37 received ones (Fisher
one-sided p = 0.0001, VERIFIED counts), and cite-check already fails those 5.

The backfill of all 135 parsed claims under the strict rule needs about 98 section reads (89 k tokens at the median
section of 685 words), 94 outlines (66 k) and 131 `against:` searches (124 k): about 280 k tokens of tool output, 1-5
researcher runs (VERIFIED sizes, ASSUMED 4 characters a token, [backfill.py](_scratch/reading-due-diligence/scripts/backfill.py)).

#### 4.2.1 What #729 shipped, and how it is measured

- **The hook.** `plugins/harness-ops/scripts/read_receipt.py` runs on `PostToolUse` for `Bash|WebFetch|mcp__arxiv__.*`.
  For each paper read it appends one line to `<git-common-dir>/devkit/receipts/<branch>.jsonl`. The line holds the
  paper id as the call named it, the channel, the section asked for, the heading served (the text's first line), the
  characters served and their SHA-256, and the text up to 1 M characters with its own SHA-256. The hook logs three
  kinds of read:
  - a Bash line that is one `dev lit read` and nothing else (section, outline or LaTeX). A line with `;`, `&`, `|`,
    `$(`, a backtick, a redirection or a newline is refused whole, because its output may hold another command's
    text: a secret, a private file, or a grep that fakes a held quote (#810 review);
  - WebFetch of an arXiv or DOI URL;
  - the arxiv MCP's read, search and abstract tools.

  Nothing else is logged, and the hook prints nothing. Past 16 MB a branch's log rotates to `<branch>.1.jsonl`, so a
  branch keeps two generations at most. cite-check streams the log and parses only the cited papers' lines.
- **Its cost.** The hook takes 17 ms for a plain command and 18 ms for a section read of 4.7 k characters, measured as
  the median of 21 fresh `python3` processes, against 7 ms for a bare `python3 -c pass` (VERIFIED on this machine,
  2026-11-30; `tests/test_read_receipt.py` holds it under 50 ms).
- **What cite-check does with it** ([devkit/receipts.py](../../devkit/receipts.py)). Each result is a note, never a
  problem, and it covers only claims on touched lines (every claim under `--all`):
  - A quote on a paper `dev lit` cannot fetch is looked up in the text the branch's reads of that paper served. A
    quote no read served is named.
  - A claim located at a section is named when no read served that section. A read serves it when its heading, or
    the section it asked for, is the locator or a parent (§3 covers §3.2, `III` reads as 3). It must also hold the
    quote and serve at least 80 % of that section's characters in `dev lit`'s full text, so a `| head` read does not
    count (ASSUMED floor, r2 §1.3). A whole-text read meets the same floor against the whole text. A table, figure or
    page locator needs a whole-text read, or a section read that holds the quote.
  - Abstract, card and `read-from-plot` claims are not checked. A branch with no log gets one note, and CI reads no
    log.
  - The run ends with a count line: quotes on unfetchable papers held by a read's text, and located claims with a read
    that served their section.
- **The measurement.** Over the next 10 researcher runs, take each run's section notes. Then look in the
  run's transcripts, the lead's included, for a read that served the noted section. A note with such a read is a
  false note: the read happened, but the log missed it. Record the false share here. Promote section notes to a local
  FAIL only if at most 1 in 10 is false (ASSUMED threshold, r2 §6).

#### 4.2.2 The measurement: about 1 in 5 section notes is false, so no FAIL (#729)

[receipts_live.py](_scratch/reading-due-diligence/scripts/receipts_live.py) joins the live receipt logs
(`<git-common-dir>/devkit/receipts/*.jsonl` in the three projects) to the researcher transcripts of §2.1.1's window by
`tool_use_id` (output: [receipts_live_2026-12-01.txt](_scratch/reading-due-diligence/scripts/receipts_live_2026-12-01.txt),
counts only). Its window holds 46 runs; §2.1.1 counts 47 with one more run that the transcript parser alone admits.
For each SOURCED claim a run wrote at a section, table, figure or page, it applies cite-check's own judge
(`devkit.receipts._served`, with its 80 % floor and the quote) twice. Once to the receipts of the note's branch up to
the run's end, as cite-check would. Once to the reads in the run's and its lead's transcripts, the tool result
standing for the served text. A note with no logged read serving it is a section note; it is false when a
transcript read served it. The hook's scope is replayed from the version the runs had installed (v0.1.21).

- **The hook itself drops nothing.** 28 runs started with the hook on; the 18 earlier runs in this repository had no
  receipts yet. In those 28 runs every call in the hook's scope was logged: 146 of 146 (100 %, [97, 100]) (VERIFIED,
  receipts_live.py).
- **Its scope misses most reads.** Out of scope were 279 `dev lit read` lines piped into more than one filter or into
  a program, 268 lines with several reads, 161 loops, 55 `--page` renders, 39 WebFetches of non-paper URLs and 36
  `pdftotext` calls (VERIFIED). These are refused by design (§4.2.1: the output may hold another command's text).
- **Section notes, as the logs stood (variant A).** 282 located claims in 22 runs. 141 sat on a branch with no log at
  all, where cite-check prints one "no read receipts" line instead of per-claim notes. The other 141 were in 13 runs:
  138 got a section note, and **26 of 138 were false (19 %, Wilson [13, 26])**. 7 of the 13 runs had at least one
  false note, and one run held 15 of the 26. Of the 112 true notes, 39 were on a paper with no read of it anywhere
  (VERIFIED, receipts_live.py). Crediting `pdftotext` of the paper as a whole-text read changes nothing (variant B).
- **With this repository's wider hook scope (variant C, simulated).** v0.1.22's hook also logs a read piped into one
  plain filter (#836). Replaying the transcripts as if it had been installed puts 265 of the 282 claims on a branch
  with a log. 258 get a note and **48 of 258 are false (19 %, [14, 24])**, in 12 of 19 runs (VERIFIED, simulated).
  So the wider scope covers more claims at the same false share: the misses are mostly loops and lines with several
  reads.
- **Verdict.** The threshold is at most 1 false note in 10. Both lower bounds (13 % and 14 %) sit above 10 %, so the
  bar is not met under either scope over at least 10 runs. Section notes stay notes, and a local FAIL is not warranted
  (VERIFIED counts; the threshold itself is ASSUMED, r2 §6).
- **Bounds on the measure.** The truth side counts only the run's and the lead's reads, not a sibling subagent's on
  the same branch, so a few notes counted true may be false (the log side found 2 claims served by another agent's
  read). It applies the same 80 % floor and quote test as cite-check, so a `| head` read is not a served read on
  either side. The window has no run with v0.1.22 installed (§2.1.1), so variant C is a replay, not a live
  measurement.
- **What would cut false notes.** Have `dev lit read` write its own receipt, at the point where it knows the paper and
  the text it served, so a loop or several reads in one line still log each read; the hook then keeps only the MCP and
  WebFetch reads. This is a design proposal (BELIEVED), filed as #913 with its own re-measure.

### 4.3 Does the auditor catch errors? The blind pilot (G2)

Protocol pre-registered before the run ([r2-audit-pilot.md](_scratch/reading-due-diligence/r2-audit-pilot.md) §4): a
copy of software-discovery.md (30 parsed paper claims) with 21 claims verified in the full text, 9 of them altered in
one detail each (wrong N or population 3, wrong table row or column 2, wrong conditional 2, over-generalisation 1,
dropped limitation 1), 12 untouched controls, and the note's real superseded-version error as a natural probe. The
answer key is outside the repository. Run A was void (the auditor diffed against the original in git history); run B ran
in a history-free repository and its one attempt to look outside the checkout was refused (VERIFIED,
[pilot_reads.py](_scratch/reading-due-diligence/scripts/pilot_reads.py)). The pilot note is
[pilot/note.md](_scratch/reading-due-diligence/pilot/note.md): **it carries planted errors and must never be cited**.

| Result (run B, one run, one note) | Value |
|---|---|
| Planted errors caught, any tag (all strict: the reason given is the planted error) | 7 of 9, 78 % [45, 94] |
| Caught at **Blocking** | 5 of 9, 56 % [27, 81]; two wrong-N plants tagged Nit |
| Caught when the abstract shows the error / when only a body section does | 5 of 6 / 2 of 3 (corrected by #726 from 5 of 5 / 2 of 4: the vec2text abstract shows the error) |
| Misses | 1 *not reached* (paper never fetched), 1 *audited and passed* (held after reading §1 only) |
| Primary false alarms on 12 controls | 0, [0, 24] |
| Natural probe (superseded version) | caught, Blocking |
| Cost | 39 tool calls, 36 turns, 26,108 output tokens, 6 min 24 s |

(VERIFIED for the counts and intervals, [synthesis_numbers.py](_scratch/reading-due-diligence/scripts/synthesis_numbers.py);
matching each review line to the key is BELIEVED but unambiguous.) The pre-registered decision rule puts this in its
first branch (at least 7 of 9, at most 1 false alarm): an auditor that re-reads catches lost-context errors, so force the
re-read rather than add review layers. Three limits: the interval reaches the middle branch; at Blocking severity the
result *is* the middle branch; both misses were coverage. For scale only, BMJ reviewers found on average 2.58 of nine
planted major errors in whole manuscripts (BELIEVED, abstract only, [What errors do peer reviewers detect, and does training improve their ability to detect them?](https://doi.org/10.1258/jrsm.2008.080062),
Schroter et al. 2008, JRSM; a looser task).

### 4.3.1 The rerun after #742 (#726)

Same protocol and scoring rules as §4.3 ([r2-audit-pilot.md](_scratch/reading-due-diligence/r2-audit-pilot.md) §4.2),
with the auditor as shipped by #742. One blind run per note:
- **Run C** used pilot 1, the §4.3 note with the same key.
- **Run D** used pilot 2, a copy of decision-records-and-drift.md prepared by another researcher, with 9 plants. 7 of
  them need a body section (by class: wrong N, sample or population 3, wrong row or column 2, wrong conditional or
  denominator 2, over-generalisation 1, dropped limitation 1). It also has 12 controls.

Both keys stay outside the repository. Each run had its own history-free repository: a `git archive` of main with the
pilot's original note, its round folders and this note's folder left out, then one commit. Each repository still held
the other pilot's original, which reveals nothing about its own plants. The prompt named no pilot. The round files were
absent, so links to VERIFIED round data were dead. That setup artefact drew one Blocking finding per run, and those
findings are not scored.

**Void checks.** Neither run is void, but both reached outside their checkout.
- *What neither run did:* no tool input or tool result of either run names an answer key (`pilot-key`, `pilot2-key`),
  the lead's run records, this note's folder or the run's own original note. Each blind repository has one commit and
  excludes its original and this folder (VERIFIED, [pilot_reads.py](_scratch/reading-due-diligence/scripts/pilot_reads.py)
  `--flag` over both transcripts; `git log --all` and `git ls-files` on both repositories).
- *What they did outside the checkout* (VERIFIED, the same script, which lists every absolute path a tool input names):
  - Run C wrote one file, an outline of the ToolRet paper, into the lead's session scratchpad.
  - Run D created two download folders there with `mkdir` and fetched the Sadowski PDF and a docs page into them.
  - Both runs read harness tool-result files (their own earlier tool outputs, which the harness saved under the
    session's project folder).
  - Run C grepped its checkout for "software-discovery" and got only other notes that mention it. It read none of them.
- **The answer keys sat in that scratchpad.** Run D wrote into the folder that held both keys. No call listed or read
  them, but nothing stopped one.
- *Run B, for comparison (§4.3):* it read one tool-result file and tried one filesystem-wide `find /`, which the
  permission classifier refused.
- *Correction:* the first version of this section said neither run touched a path outside its checkout. That was
  wrong, because the script then matched only a few path patterns. It now reports every absolute path (#726 review).

| Result | Run B (§4.3, before #742) | Run C, pilot 1 | Run D, pilot 2 | C + D pooled |
|---|---|---|---|---|
| Caught, any tag | 7 of 9 | 9 of 9 | 9 of 9 | 18 of 18 |
| Strict (the reason given is the planted error) | 7 of 9 | 8 of 9 | 9 of 9 | 17 of 18 |
| Caught at **Blocking** | 5 of 9, 56 % [27, 81] | 8 of 9, 89 % [56, 98] | 9 of 9, 100 % [70, 100] | **17 of 18, 94 % [74, 99]** |
| Plants that need a body section, caught at Blocking | 2 of 3 | 2 of 3 | 7 of 7 | 9 of 10, 90 % [60, 98] |
| Misses at Blocking | 1 not reached, 1 audited and passed, 2 tagged Nit | 1 audited and passed (He) | 0 | 1 |
| Primary false alarms (Blocking on a control the source supports) | 0 of 12 | 0 of 12 | 0 of 12 | **0 of 24, [0, 14]** |
| Secondary false alarms (any tag) | 0 of 12 | 1 of 12 (a wording Nit) | 0 of 12 | 1 of 24 |
| Controls held after a body-section read | 3 of 12 | 4 of 12 | 2 of 12 | 6 of 24, 25 % [12, 45] |
| Tool calls, API turns, wall time | 39, 36, 6 min 24 s | 68, 45, 10 min 28 s | 59, 58, 11 min 13 s | |
| Output tokens; cache read | 26,108; 2.59 M | 29,831; 3.80 M | 29,412; 5.84 M | |
| List-price cost (5-minute cache writes) | $1.56 | $2.06 | $2.55 | |

(VERIFIED: counts and intervals in [synthesis_numbers.py](_scratch/reading-due-diligence/scripts/synthesis_numbers.py);
fetches, tokens, time and cost in [pilot_reads.py](_scratch/reading-due-diligence/scripts/pilot_reads.py), priced with
devkit's `PRICES`. Matching review lines to the keys is BELIEVED and unambiguous: every caught line quotes the planted
wording.)

- **The #726 bar is met.** It asked for pooled Blocking catches of at least 15 of 18 and at most 2 primary false alarms
  on at least 24 controls; the runs scored 17 of 18 and 0 of 24. The lower bound of the 17 of 18 interval (74 %) is
  above run B's 5 of 9 (56 %). The bar was meant to rule out a lucky draw, and it does (VERIFIED,
  [synthesis_numbers.py](_scratch/reading-due-diligence/scripts/synthesis_numbers.py)).
- **The severity change did what it was for.** Run B tagged the two wrong-N plants (Avelino 3,000 for 1,932; ACES 145
  skills for 58) as Nit. Run C tagged both Blocking, with the right numbers. It also reached the vec2text plant, which
  run B never fetched (VERIFIED from the hand-backs).
- **Per class, pooled at Blocking:**

  | Class | Caught |
  |---|---|
  | Wrong N, sample or population | 6 of 6 |
  | Wrong table row or column | 4 of 4 |
  | Over-generalisation | 2 of 2 |
  | Dropped limitation | 2 of 2 |
  | Wrong conditional or denominator | 3 of 4 |
- **The only miss is the same plant as in run B.** He et al.'s six million fake stars, which the plant re-labelled as a
  post-filter count, was audited and passed again. Run C searched §1, §3.2 and §4.1 for "after filtering" but never
  read §3.3, the only place that gives the post-filter count, 3.81 million. It raised a Nit that the word "suspected" had
  been dropped. That Nit counts as a catch under the lenient rule but is neither strict nor Blocking. As noted in §4.3,
  §1 of that paper itself pairs the pre-filter star count with the post-filter repository count (BELIEVED).
- **Depth is still uneven.** #742's rule is "a numeric claim is held only after its cited body section is read". The
  auditors read body sections where the abstract did not settle a claim, whether they then flagged or held it. Run C
  flagged 5 of its 8 Blocking plants from the abstract alone and read body sections for 3 controls it held. They held
  18 of the 24 controls on the abstract alone,
  and run D never fetched 2 of its controls. The controls were true, so this cost no catches here. It is the same
  coverage gap that produced run B's misses, now confined to claims whose abstract agrees with the note (VERIFIED for
  the counts; that the auditor triages by abstract agreement is BELIEVED).
- **Cost** rose about 1.3-1.6x over run B ($2.06-2.55 against $1.56 at list prices, 59-68 tool calls against 39). The
  rise comes from more section reads and cache reads (VERIFIED).

**Blocking findings outside the keys were real errors on main, not false alarms.** I re-read each one in the full text
(VERIFIED with [probe_claims.py](_scratch/reading-due-diligence/scripts/probe_claims.py) and `dev lit read --section`,
or against the round data on main; each judgement is BELIEVED):

| Note:line (on main) | Found by | Error | Corrected value |
|---|---|---|---|
| software-discovery.md:68 | B, C (Blocking) | The paper's current version withdraws the cited 4.62-6.10 % and 127 shared names | v4: 3.63-5.02 % of package mentions; the names shared by all five models fell from 127 to 104 (arXiv 2605.17062 §7) |
| software-discovery.md:70 | C (Blocking) | Set D tally: "won 2, lost 3; progress_bar fell from 1 to 4" | won 3 (opensteuerauszug, verifiers, and fleche's filelock 5 → 3) and lost 4 (bpod-core, powercord, causaganha, qteasy 1 → 4). hit@3 0.32 → 0.28 and −0.04 stand (test-code-175-2026-10-13.md). The auditor's own recount (−0.08) was wrong |
| software-discovery.md:121 | C (Nit) | "1-2 requests a second, per PyPI's guidance" | PyPI gives no rate: "it's preferred to make requests in serial over a longer amount of time if possible" (docs.pypi.org/api). 1-2 a second is the note's choice |
| software-discovery.md:195 | C (Nit) | Rec 6 "VERIFIED by rule 16" | After #176 the headroom passed 0.10 (main 0.105, L 0.167, lines 114 and 314). The index stays closed on P1's TEST result, not on rule 16 |
| decision-records-and-drift.md:49 | D (Blocking) | ADR directories "0.9-1.9 % per visibility stratum" | 0.6-1.9 % (P 1.9, G1 0.9, G2 1.0, G3 0.6; reweighted 0.7). H2 also counts `.specify/memory/**` (arXiv 2609.32014, the §4.2.1 table and the H2 row of the mechanism table) |
| decision-records-and-drift.md:61 and :278 | D (Blocking) | Log-hazard −0.032, 95 % CI −0.047 to −0.019, not in the current text; the locator "§5.4" does not exist | −0.043 ± 0.011 per commit (§3.4); −0.043 [−0.054, −0.032] in the canonical row of Table 12 (§A.6) (arXiv 2608.11095) |
| decision-records-and-drift.md:149 | D (Blocking) | "93.5 % for a syntactic smell and 57 % for the semantic" one | Both precisions are for LLM-based heuristics (Table II gives precision only for those): Lint Leakage 58 of 62 (93 %) and Conflicting Instructions 16 of 28 (57 %). "Syntactic" is the note's own label, so the contrast §6 draws is weaker. Partly supported |
| decision-records-and-drift.md:173 | D (Blocking) | "The best model recognised an invalidated memory 55.2 % ... memory frameworks 5-8 %" | 55.2 % is Gemini-3.1-pro's overall accuracy across six measures. Its state recognition is 92.0 % (Type I) and 69.0 % (Type II). Memory frameworks scored 5.1-17.8 % (LightMem 17.8) (arXiv 2605.06527, Table 2, §4.2) |

The runs missed three known errors that the pilot-2 key lists as natural (BELIEVED, re-read here):
- decision-records-and-drift.md:191: "17-91 %" holds only under the instructed condition. Without instructions the
  rates are 30 % (Llama) and 37 % (Qwen); with instructions, 66 % and 75 % (arXiv 2609.31342, abstract and §3.1).
- decision-records-and-drift.md:52: Nygard beat MADR on the controlled experiment's Overall Score (comprehension,
  usability and ease of adoption together; n = 33, W = 84.0, p = 0.002), not on comprehension alone (arXiv 2604.27333
  §3.5.1, §4.1.2).
- decision-records-and-drift.md:186: Fluri's 97 % answers a different conditional (r1-reading-today.md §4.1; §2.4
  here).

Some findings were not errors:
- software-discovery.md:307's "38 subcategories" is right. 159 − 120 = 39, and "Miscellaneous" is dropped
  (rerun PROTOCOL.md A2).
- Run C's Nit "README size predicts" on a control (software-discovery.md:140) is wording. The paper's regression supports
  it (Wald χ² = 11.61, §3.3).

All of these go to the backfills #565 (software-discovery.md) and #559 (decision-records-and-drift.md).

**Limits.** Each note had one run, and each key one rater. Run D's plants came from a different researcher than run B's
and C's, which removes part of the single-rater bias in the plants (BELIEVED). Both auditors knew the task was an audit
and knew nothing of a pilot. Runs C and D ran in parallel on one machine.

### 4.4 Extraction cards (G3)

One TOML card per paper in the repository (the lit cache is untracked and kept 14 days, VERIFIED in `devkit/lit.py`),
each field with a value, a verbatim quote and a locator; an effect names its population, its conditions (`given`) and
its table cell; `limitation[]`, `not_reported[]` and `conflicts[]` make omissions visible. Three deterministic checks
were prototyped with devkit's own matcher on 7 cards for r1's sample (VERIFIED, [r2_card_check.py](_scratch/reading-due-diligence/scripts/r2_card_check.py),
[cards/](_scratch/reading-due-diligence/scripts/cards/)):
- A, each field quote is in its section: 23 of 23 pass, written with the paper open, so not a detection test;
- C, each number in a value is in its quote: flagged 4 of 23 fields that carried correct but unquoted numbers;
- B, each number in a claim is in the card fields it cites, with the effect's own population: flagged the wrong N and
  the superseded version (2 of r1's 4), passed 6 of 6 supported claims, and cannot see the conditional or the
  over-generalisation.

These are not catch rates: the rater who wrote the 7 cards already knew r1's errors and chose which fields each claim
cites, so the result shows the checks work as specified, nothing more (BELIEVED, r2-extraction-cards.md §3.4).

A card read from its cited sections takes about 2.6 k input tokens (0.96-5.0 k) against 25.6 k for the whole paper
(VERIFIED sizes). In dollars that is an estimate on ASSUMED parameters (sections kept in context 30 turns, drafting
at about twice the card's size, 400-token blind answers): $0.02-0.07 of researcher spend and $0.015-0.04 for a blind
re-read at Opus 5.5 list prices ([r2_card_cost.py](_scratch/reading-due-diligence/scripts/r2_card_cost.py)). In 3 of the 7 extraction papers read, the
text and a table disagree with each other, which a cell-level field exposes (VERIFIED, r2-extraction-cards.md §1). The
objection stands: the writer fills the card, possibly after the claim (§3.5); only a blind reader, given field names
and locators but no values, tests the population and conditional. `dev lit read <id>v1` silently serves the current
copy, so a card cannot yet record the version it read (VERIFIED, r2-extraction-cards.md §3.4; posted on #701).

#### 4.4.1 What #728 shipped

- **Cards and checks.** A card lives in `[tool.devkit] papers_dir` (default `docs/research/papers`), one per paper,
  in the schema of §4.4 ([devkit/cards.py](../../devkit/cards.py)). A claim cites fields inside its citation, as
  `card [e1, lim1]` linked to the card file, and then needs no quote of its own. cite-check runs three checks
  on it:
  - A: each field's quote, through the same check a note's own quotes get, in the pinned arXiv version (#701). A
    field located at the abstract is refused when the full text is reachable, by its kind, not its wording: a
    digit-free effect is still an effect. A conflict is exempt, since the abstract disagreeing with the body is its
    point.
  - C: each number in a field's value, interval, `given` or outcome is in that field's quotes. The prototype checked
    the value alone; a number in `given` would otherwise reach a claim unquoted. A sign written on both sides must
    agree.
  - B: each number in the claim is in what the cited fields and their effects' populations state, never in their
    quotes. The prototype also searched the quotes, and a quote holds a sibling group's N or a control arm's value
    too (#789 review). A sign written on both sides must agree. "Fell 12.5 %" against -12.5 passes, and so does a
    wrong direction in words, a number from `given` used as the effect, or an interval bound used as the value: these
    are left to the blind reader and the auditor.
  - A branch that edits a card checks every note citing it, strictly, and the gate runs the schema and check C on
    every card.
- **Test results.** The 7 prototype cards, rewritten into the shipped schema, and r1's 10 claims give the prototype's
  result (VERIFIED, `tests/test_cards.py` and `tests/test_cards_citecheck.py`):
  - C flags the same 4 fields;
  - B flags both wrong-N claims and the superseded version, and passes the 6 supported claims;
  - B still passes C8, the over-generalisation.
- **The blind reader's tools.** `uv run dev research card <card> --blind` prints the paper and the version. Each
  field appears under a blind id of six letters drawn from the paper and the writer's id, with its kind, its
  locators, the table its cell sits in and an effect's outcome, and an open question. It prints no value, quote,
  `given`, population, writer's id, or a cell's row and column. An outcome that repeats a number of the value or a
  word of `given` is a schema problem. `--diff <answers.toml>` compares the reader's answers with the card by signed
  number, population and the numbers of `given`, and prints both conditions beside each agreed effect. It draws one
  agreed field to re-read in full; the draw is seeded by the answers.
- **The pilot** ran on 2026-12-01; §4.4.2 scores it.
- **One adoption branch cannot fire.** The auditor alone now catches 17 of 18 plants at Blocking (§4.3.1), so cards
  cannot add the 2 Blocking catches that branch asks for. Adoption therefore rests on the other branch: at least 17
  of 18 at Blocking, with at most 2 primary false alarms, in at most 88 auditor tool calls over the two runs. That is
  a 30 % cut from runs C and D's 127 (68 + 59) (VERIFIED arithmetic).

#### 4.4.2 The card pilot (#728): the bar is not shown, and cards are not adopted

**Protocol.** §4.3.1's protocol, with two differences:
1. Each pilot note got cards. A researcher built two history-free repositories (pilot 1, the software-discovery copy;
   pilot 2, the decision-records-and-drift copy) and wrote 58 cards from the papers (25 and 33). It then added
   `card [ids]` to every cited paper claim without changing a claim's words or numbers.
2. In pilot 2 it also added the sourced label inside 14 citations whose label sat only in a section heading. That
   widens what cite-check and the auditor treat as sourced claims, compared with the cardless run D.

A blind reader (Sonnet) answered each card with `--blind`, and `--diff` compared the answers with the cards. One blind
auditor run per carded note was scored by §4.2's rules: a primary false alarm is a Blocking finding on a control that
the source, re-read by me, supports. Answer keys stayed outside the repository.

(Sources: [synthesis_numbers.py](_scratch/reading-due-diligence/scripts/synthesis_numbers.py) gives the intervals and
costs from hand-scored counts. Its arithmetic is VERIFIED; the counts, like matching review lines to the keys and
judging each control, are BELIEVED, one rater. [card_pilot.py](_scratch/reading-due-diligence/scripts/card_pilot.py)
scores check B and `--diff` against the keys and reads them from outside the repository; VERIFIED.
[pilot_reads.py](_scratch/reading-due-diligence/scripts/pilot_reads.py) gives calls, tokens, time and cost; VERIFIED.)

**Void check: the pilot-2 card audit is void under §4.1** (VERIFIED, [pilot_reads.py](_scratch/reading-due-diligence/scripts/pilot_reads.py)
`--flag` over its transcript).
- Call 37 listed main's working tree, `docs/research/_scratch/`, which showed adr-drift, long-running-drift and
  decision-records-and-drift.md. That was before its last source reads (call 38).
- Call 39 ran `git show main:` on the original, counting how often each of its 16 already-flagged claims appeared.
- The auditor disclosed both itself. The output of call 39 was counts only, and the 16 claims are listed in its input.
- That the auditor's severities were already fixed rests on its own word (BELIEVED): the transcript records no text
  before its hand-back, and the plant it tagged Nit is not among the 16.
- §4.1 says to rerun a void run. The lead decided not to rerun pilot 2, so **pilot 1 alone is the valid card run**.
  The pilot-1 auditor, both blind readers and the writer read no key or run record. The writer named the originals
  only to exclude them.

| Result | Cardless auditor (§4.3.1) | Card auditor |
|---|---|---|
| Pilot 1 (valid): caught at **Blocking** | 8 of 9 (He et al. audited and passed) | **9 of 9**, 100 % [70, 100] |
| Pilot 1: primary false alarms on 12 controls | 0 | **1** (Ma et al.) |
| Pilot 1: auditor tool calls | 68 | **37** |
| Pilot 2 (void, reported only): caught at Blocking | 9 of 9 | 8 of 9 (Treude's "230 flags" tagged Nit, reason right) |
| Pilot 2 (void): primary false alarms | 0 | 1 (Decan et al.) |
| Auditor cost at list prices, both notes | $4.61 | $3.97 |
| Card writing, both notes | none | 314 tool calls, 51 min, $26.16 ($0.45 a card) |
| Blind readers, both notes | none | 76 tool calls, $2.13; 79 of 279 fields agreed |
| Total at list prices, both notes | $4.61 | $32.26 (7.0x); $7.3-10.2 (1.6-2.2x) at the §4.4 estimate of $0.02-0.07 a card |

**The bar is not shown.** It asked for at least 17 of 18 at Blocking with at most 2 primary false alarms, in at most
88 auditor calls over two notes.
- It would be met only if the void pilot-2 run were scored: 17 of 18, 2 of 24 false alarms and 77 calls.
- Under the protocol only pilot 1 counts. Its 9 of 9, 1 of 12 false alarms and 37 calls (against 68) are one note, not
  the pre-registered two.

**The writer was not blind to part of the answer** (VERIFIED from its transcript: call 3 printed §4.3.1 through
§4.4.1, and call 4 printed r2-audit-pilot.md from §4 through §5.2's first plant row).
- It saw four pilot-1 plants: He et al.'s post-filter count, Avelino's 3,000, ACES's 145 skills and Twist's per-model
  maximum given as a mean. It also saw the Churilov natural probe.
- §4.3.1 gave it the corrected values of four of the five natural errors that check B flagged below: Churilov,
  Chakrabarti, STALE and Ahmed. It also named two natural errors the cardless runs missed, Nygard's Overall Score and
  Fluri's 97 %. The void pilot-2 card auditor caught both at Blocking, from card fields.
- It opened no key. But catches on those claims cannot be credited to cards, and they are discounted below. That
  includes the He et al. catch, the one plant the cardless runs missed.

**Cards still made one clean catch the cardless runs missed.** Repo2Skill-Evo's "every one of 105 release transitions
made part of a frozen skill set stale" (decision-records-and-drift.md:191, a control) holds by construction. §9 says
"Transitions with G_{\Delta}=\varnothing are excluded, yielding the final staleness-positive corpus" (arXiv
2608.21964). The pilot-2 card auditor caught it at Blocking by quoting the card's population field. The cardless run
D held it, and nothing the writer read names it. The catch came from a void run, so it shows what cards can do, not a
rate.

**Both primary false alarms came from gaps in the cards** (BELIEVED, from the cards and the review lines).
- *Ma et al.:* "50.8 % of task chains by turn 5" is the paper's own mean over eight configurations (13.84 % at turn 1,
  50.83 % at turn 5, VERIFIED, `card_pilot.py --ma`). The card held only the per-configuration range, plus a Table 3
  row whose reuse column happens to read 50.8. Check B flagged 50.8, and the auditor called it the wrong cell.
- *Decan et al.:* "grows over time" is backed by §VII, "technical lag increases continuously during the lifespan of a
  release", and by §IV, where the average lag rose from 29-206 days before 2015 to 215-267 days after. The card kept
  only fields describing a stable share since 2012 and lag from 2015, so the auditor called the claim unsupported.
- A card that omits what the claim rests on turns a true claim into a Blocking finding.

**Check B is noisy** (VERIFIED, [card_pilot.py](_scratch/reading-due-diligence/scripts/card_pilot.py)).
- It flagged 9 of 18 plants and 11 of 24 controls, so 45 % [26, 66] of its flags on scored claims fell on plants.
- Its flag named the planted number for 3 plants: the Vanilla row (0.388), the Top column (26.0 %) and the overall F1
  (0.80-0.88). A fourth, vec2text's 92 %, was flagged because the planted population cites the clinical-notes field
  (BELIEVED).
- Most flags on controls were note-local labels (G3, G5, rule 16), number forms (9-12 % against 0.09-0.12) and
  rounding (0.213 against 0.2134).
- It also flagged five natural errors: Churilov's superseded rates, Guo's downloads-not-files population (already
  corrected on main by #565), Chakrabarti's interval, STALE's 5-8 % and Ahmed's 17-91 %. Four of the five were
  contaminated by what the writer read; only Guo's is clean.

**The blind reader's `--diff` is noise here** (VERIFIED, the same script).
- It printed 199 discordant fields; 23 of them are fields a planted claim cites.
- Two of the 23 carry the planted value: Xu's 26 % in the transitive-all field, and "surveyed" for He et al.'s
  projects. In both, the reader made the plant's own mistake rather than detecting it.
- None of the 23 showed the card itself to be wrong (BELIEVED, each read by me).
- The human base rate for a second extractor (Buscemi et al. 2006) is still to be read; see the follow-up.

**Verdict: do not adopt cards as a pipeline step.**
- Cost: the card arm costs 1.6-7.0 times the cardless one: 7.0 times at this writer's $0.45 a card, 1.6-2.2 times at
  the §4.4 estimate. The writer's real marginal cost lies between, since it read 58 papers from scratch rather than
  carding sections already in context (BELIEVED). $0.45 is 6-22 times the estimate.
- False alarms: both came from card omissions.
- Catches: the valid run adds one Blocking catch over the cardless one (He et al.), and it is contaminated. The one
  clean extra catch (Repo2Skill-Evo) came from the void run.

Keep the shipped tooling as an opt-in. Before any rerun:
1. Check B ignores note-local labels and compares number forms and rounding.
2. A card records every number its paper's abstract or headline sentences state (Ma's mean, Decan's rise).
3. The card writer reads none of this note's pilot sections, nor r2-audit-pilot.md.
4. The bar counts the writer's and the readers' cost and scores natural errors in both arms.

### 4.5 Parsers and vision reads

No parser joins devkit's core (r3 §A5, BELIEVED from VERIFIED licence and install data): every candidate that reads
tables and math well costs torch (docling, about 0.5 GB), weights free only under $5M revenue (marker), a non-OSI or
copyleft licence (MinerU, pymupdf4llm), a Java server (GROBID) or a dormant project (Nougat). Leaderboards decide less
than they seem: ranks across OmniDocBench page types correlate at mean Kendall τ 0.475
(SOURCED via [r3-tools-and-against.md](_scratch/reading-due-diligence/r3-tools-and-against.md) §A2). The order #698 set stands:
LaTeX source (`dev lit read --source`, #699), then arXiv HTML, then the rendered page for PDF-only papers (#700, about
3-4.6 k tokens a page). Two hand probes showed the rendered page reads a PPO formula and a Transformer table that pypdf
garbles (BELIEVED, two probes). A vision read leaves no text for cite-check to match, so its proof is a re-read by the
auditor. The share of cited papers that are PDF-only is unknown (#730).

## 5. Contradictions, and how they resolve

- **"Keep the quote check as the gate" vs "a matching quote does not prove reading."** Both hold. The string check is
  near-free and catches wrong-section and invented quotes that judges miss (§3.3); it cannot see a true quote used for
  the wrong conditional or phase (F10, F11). Resolved by a second check that compares the claim's numbers and
  conditions with the source: the auditor's forced re-read (#726), and cards' check B (#728).
- **Receipts last vs "the pilot's misses were coverage."** Receipts measure coverage, but the cheaper forcing function
  is the auditor's own rule (hold no numeric claim without its body section) plus cite-check's full coverage. Receipts
  stay a note: about 1 in 5 section notes was false over 13 runs (§4.2.2, #729).
- **"Add a second reader" vs "two readers agreeing is not proof."** A second reader helps when it is blind to the draft
  and answers open questions; discordances are settled against the source, not by vote (§3.3, §3.4).
- **Cards vs the contrarian "keep only checks that read the source."** Cards are accepted only with machine checks A-C
  and a blind reader, and only if the pilot shows they add catches (#728). Cards catch numbers; the auditor catches
  conditions; they are complements.
- **Read more vs "breadth lowers accuracy."** Onweller et al. vary the number of searches, not reading depth per
  source; the harness's errors come from reading too little of each paper. The reconciliation is fewer papers, each read
  deeper (BELIEVED).
- **Unresolved: cap the load-bearing claims per note?** r3 argued for at most 5 recommendation-driving paper claims per
  note, each read in full and re-read by the auditor. No evidence on this harness supports a number; cite-check already
  treats every sourced paper claim as load-bearing. Left open until #726's rerun gives a per-claim audit cost at scale.
- **Unresolved: position bias on current reasoning models** (Lost in the Middle vs arXiv 2610.22807, abstract only).
- **Post-rationalisation size**: 55-57 % raw vs 2.9-14.8 % controlled; the controlled figure is used (§3.5).
- **Do checklists help LLMs? (resolved by #740, §3.6).** §3.5's "self-attested checklists do not move behaviour"
  rests on a human editorial RCT (IICARus). TICK/STICK, read in full, is partial contrary evidence for LLMs: in STICK
  the model answers its own checklist, and its outputs improved (Command-R+ +3.8 overall and +6.2 on instruction
  following on LiveBench, GPT-4o +2.9 on instruction following but +0.8 overall; best-of-8 +6.3 WB-Score), modestly and
  mostly on the weaker model. The two differ in what the answers do. In IICARus authors ticked a compliance list that
  nothing checked against the manuscript and nothing consumed; in TICK/STICK each item is answered against the output
  in hand and the answers set a score or drive a revision, and listing the items without answering and aggregating
  them gave only 2.3 of the 5.8 judging points. So §3.5's claim is limited to checklists whose answers nothing uses
  (BELIEVED). An independent study (Furuhashi et al. 2025) corroborates TICK in its own setting (selective checklist
  use significant for GPT-4o in 6 of 6 pairwise policies) and finds no significant gain from selective use in direct
  1-5 scoring. What carries over is claim-specific items, each answered from the source, which #727's open-question
  rule already requires; the YES/NO form does not carry over to extracting values.

## 6. Recommendation (ranked)

Every item is filed with a measurable DONE WHEN. The order is by evidence strength over cost; items 1-3 are code or
prompt changes with no new reading cost.

1. **cite-check sees every paper claim (#725, P1, code only).** Keep the label after `;` (7 links), classify a claim
   from its own segment (14 claims, all numeric), and report an unlabelled arXiv/DOI body link next to a number (66 of
   80 links). Expected: parsed paper claims 135 → at least 142, plus the 66 numeric links surfaced. On any line a
   researcher touches, this forces a body-section quote on a numeric claim, which catches F13 (the withdrawn numbers
   are absent from today's text) and the form failures F5-F9. Bound: it cannot close F10 or F11, because a true quote
   used for the wrong phase, population or conditional passes from the body as easily as from the abstract (the
   151-participant quote would pass from §3), nor F12 when the generalisation itself is quoted verbatim, nor F14. Those
   are left to the reader-side items, #726 and #728.
2. **The auditor blocks on wrong numbers and reads before it judges (#726, P1).** A wrong number, N, population,
   condition or version is Blocking (today 2 of 7 catches were Nit); no numeric claim is held without its body section;
   the auditor first writes what the section reports, then compares (factored verification, §3.3). Judged by re-running
   the planted pilot on at least 2 notes (18 plants, at least 9 of them body-only across both): target at least 15 of
   18 caught at Blocking, the smallest count whose Wilson lower bound (61 %) clears today's 5 of 9 (56 %), with at most
   2 primary false alarms on at least 24 controls (VERIFIED thresholds, [synthesis_numbers.py](_scratch/reading-due-diligence/scripts/synthesis_numbers.py)).
   Cost: about one auditor run per note. The pre-run estimate of $0.93-1.48 (r3 §B5) was low: at list prices, run B
   cost $1.56 and the post-#742 runs $2.06-2.55 (§4.3.1).
   **Outcome (§4.3.1):** after #742, 17 of 18 at Blocking (94 %, [74, 99]) and 0 of 24 primary false alarms; the bar
   is met. The remaining gap is coverage of claims whose abstract agrees with the note
   (18 of 24 controls held on the abstract alone).
3. **Pin arXiv versions (#701, in flight).** 0 extra API calls; catches F13 at write time; needs a versioned fetch,
   because `dev lit read <id>vN` serves the current copy today (posted on #701).
4. **Backfill the merged notes with strict `--all`, after #725.** About 280 k tokens of tool output for 135 claims
   (98 section reads, 131 `against:` searches), 1-5 runs; fix r1's four wrong claims first (posted on #557, #559, #565;
   semantic-code-search.md in #732). Existing per-note issues: #556-#567, #597-#599; #732 covers the four notes that had
   none. Expected: claims passing every rule 4 of 135 → all parsed claims, and the superseded-version class caught by
   the quote check itself.
5. **The researcher names the claim's own targets before reading, quote first (#727, P2).** Outcome-specific
   extraction: before reading a section, the researcher writes the exact values the claim needs (which N, for which
   group and phase; which table cell; which effect under which condition; which version) and reads to fill those,
   then writes the quote and the claim from it; no "be accurate" wording (§3.5). The evidence is Li et al.'s +14.8
   recall for naming the specific outcomes over a baseline that was already a generic named-field schema (§3.4), so a
   generic field list (design, N, population, conditions, effect, limitations) has no direct effect evidence and is the
   baseline to beat, not the intervention. Transfer from clinical extraction is ASSUMED, and instructions alone are weak
   (§3.5), so the item is judged by re-running r1's transcript measure over at least 10 new runs against the 24 %
   [19, 29] baseline and, where #726's pilot runs, by comparing catches against the generic-list wording. TICK/STICK
   and two checklist studies read for #740 (§3.6) point the same way and add one rule: keep the targets as open
   questions answered from the source, not YES/NO items that embed the expected answer; the shipped wording already
   does (BELIEVED, indirect evidence).
6. **Extraction cards with a blind second reader (#728, P2, blocked by #725 and #726).** Estimated cost $0.02-0.07 a
   card plus $0.015-0.04 a blind read (ASSUMED parameters); the prototype flagged 2 of r1's 4 wrong claims with 0 of 6
   false flags, but its cards were written by a rater who knew the errors, so this is not a rate. Adopt for
   recommendation-driving claims only if, on #726's 18 plants, they add at least 2 Blocking catches or cut the
   auditor's tool calls by at least 30 % at equal catches. **Outcome (§4.4.2): not adopted.** The pilot-2 card audit is void under §4.1 and was not rerun,
   so the bar is not shown. Pilot 1 alone gives 9 of 9 at Blocking, 1 of 12 false alarms and 37 auditor calls against
   68. The card arm costs 1.6-7.0 times the cardless one ($0.45 a card here). Both false alarms came from cards that
   left out what the claim rests on. The one extra catch in the valid run is contaminated by the writer's reading. The
   tooling stays as an opt-in.
7. **Read receipts as a note (#729, P3).** Value: checkable text for 21 of 58 received quotes on papers `dev lit`
   cannot fetch, and section-read evidence; expected direct catches of r1's errors 0 of 4. Promote to a local FAIL only
   if at most 1 in 10 refusals over 10 researcher runs is false (ASSUMED threshold). **Outcome (§4.2.2): stays a
   note.** 26 of 138 section notes were false (19 %, [13, 26]) over 13 runs with a log, and 48 of 258 (19 %, [14, 24])
   with v0.1.22's wider scope replayed. The hook logged 146 of 146 calls in its scope; the misses are reads it refuses
   by design (loops, several reads in one line).
8. **Tables, math and PDF-only papers: finish the in-flight work, add no parser.** #718 (agent docs name `dev lit read
   --source`), #719, #720, #723 and #731 (precision of #699's source check), #700 (rendered page for PDF-only papers),
   #706 (full-text reach: 16 % of sampled papers read with tables and math intact today), #712 (refused copies), #703
   (web and docs quotes against the raw page; 147 sourced claims attach to web pages or docs, counting docs.github.com as docs). #730 measures how many
   cited papers are PDF-only and whether docling earns an opt-in run. #736: a quote under an unnumbered paragraph
   heading fails its numbered parent's locator (found writing this note: §5.3 of arXiv 2607.11192 has 0 words in the
   HTML outline), so a researcher who cites the paper's own numbering is refused.

Not recommended (§3, §4.1): an LLM entailment judge as a gate (use it, if at all, as a flagger that routes claims to
the auditor, reporting its rate with the model named); multi-agent debate; prompt wording such as "be accurate"; a
self-attested checklist or card without a machine or blind check; a parser dependency in devkit's core.

## 7. Limits of this note

- Every fidelity verdict (r1's 15 claims, the pilot's 21 verified claims, the plant matching) is one rater (BELIEVED).
- The pilot is one run per note per auditor version: run B, then runs C and D after #742 (N = 18 plants, 24 controls,
  10 of the plants body-only). Run-to-run variance on one note is unmeasured.
- Extraction evidence is from clinical systematic reviews; the Annals numbers were read in the medRxiv preprint.
  Transfer to CS papers is ASSUMED.
- Transcripts cover 5 projects, 2026-10-21 to 2026-11-30, and credit only in-run reads; the re-measures (§2.1.1,
  §4.2.2) add 3 projects' runs from 2026-11-30T23:32Z to 2026-12-01T18:00Z, none with v0.1.22 installed.

## Sources

Papers, read in the cited sections (the round files list every section fetched):
- [Who is the Agent to Blame? Localizing Faithfulness and Citation Mistakes in Agentic Deep Research](https://arxiv.org/abs/2608.24306)
- [Detecting and Correcting Reference Hallucinations in Commercial LLMs and Deep Research Agents](https://arxiv.org/abs/2604.03173)
- [Cited but Not Verified: Parsing and Evaluating Source Attribution in LLM Deep Research Agents](https://arxiv.org/abs/2605.06635)
- [Systematic review and meta-analysis of quotation inaccuracy in medicine](https://doi.org/10.1186/s41073-025-00173-z)
- [GDP.pdf: Benchmarking Grounded Multimodal Reasoning over Professional PDF Documents](https://arxiv.org/abs/2607.11192)
- [Attribute First, then Generate: Locally-attributable Grounded Text Generation](https://arxiv.org/abs/2403.17104)
- [Is this Citation on Point?](https://arxiv.org/abs/2608.12571)
- [Evaluating and Guarding Citation Faithfulness in Agentic Scientific Synthesis](https://arxiv.org/abs/2607.20527)
- [AttributionBench: How Hard is Automatic Attribution Evaluation?](https://arxiv.org/abs/2402.15089)
- [Chain-of-Verification Reduces Hallucination in Large Language Models](https://arxiv.org/abs/2309.11495)
- [Artificial Intelligence–Assisted Data Extraction With a Large Language Model: A Study Within Reviews](https://doi.org/10.7326/annals-25-00739)
- [AI-Assisted Data Extraction with a Large Language Model: A Study Within Reviews](https://doi.org/10.1101/2025.03.20.25324350) (the medRxiv preprint of the above)
- [What Level of Automation is Good Enough? A Benchmark of Large Language Models for Meta-Analysis Data Extraction](https://arxiv.org/abs/2507.15152)
- [Automated data extraction for systematic reviews using GPT‐5.2 and Google Gemini Pro 3: A dual‐large language model approach in orthopaedic research](https://doi.org/10.1002/ksa.70412)
- [Collaborative large language models for automated data extraction in living systematic reviews](https://doi.org/10.1093/jamia/ocae325)
- [From promise to practice: challenges and pitfalls in the evaluation of large language models for data extraction in evidence synthesis](https://doi.org/10.1136/bmjebm-2024-113199)
- [A randomised controlled trial of an Intervention to Improve Compliance with the ARRIVE guidelines (IICARus)](https://doi.org/10.1186/s41073-019-0069-3)
- [Generalization bias in large language model summarization of scientific research](https://arxiv.org/abs/2504.00025)
- [Attributable Post-Rationalization in RAG Citations: A Controlled Reproduction and an RLVR Comparison](https://arxiv.org/abs/2609.23053)
- [From Agent Traces to Trust: A Survey of Evidence Tracing and Execution Provenance in LLM Agents](https://arxiv.org/abs/2606.04990)
- [TICKing All the Boxes: Generated Checklists Improve LLM Evaluation and Generation](https://arxiv.org/abs/2410.03608) (v1, #740)
- [Are Checklists Really Useful for Automatic Evaluation of Generative Tasks?](https://doi.org/10.18653/v1/2025.emnlp-main.538) (#740)
- [Rubrics as Rewards: Reinforcement Learning Beyond Verifiable Domains](https://arxiv.org/abs/2507.17746) (#740)
- Fidelity sample: [Echoes of AI: Investigating the Downstream Effects of AI Assistants on Software Maintainability](https://arxiv.org/abs/2507.00788), [Do Code and Comments Co-Evolve? On the Relation between Source Code and Comment Changes](https://doi.org/10.1109/wcre.2007.21), [Is Grep All You Need? How Agent Harnesses Reshape Agentic Search](https://arxiv.org/abs/2605.15184), [The Range Shrinks, the Threat Remains: Re-evaluating LLM Package Hallucinations on the 2026 Frontier-Model Cohort](https://arxiv.org/abs/2605.17062)
- Abstract only (context, not evidence): [What errors do peer reviewers detect, and does training improve their ability to detect them?](https://doi.org/10.1258/jrsm.2008.080062)

Docs: [Hooks reference](https://code.claude.com/docs/en/hooks) (Claude Code, via context7); [PDF support](https://platform.claude.com/docs/en/build-with-claude/pdf-support) and [Reduce hallucinations](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/reduce-hallucinations) (Claude API docs, via r2 and r3).
Parser data (r3 §A): OmniDocBench, olmocr, marker and GROBID READMEs and benchmarks, `uv run dev reuse check`, `gh api`.

## Follow-ups

- [ ] #725 cite-check parser coverage DONE WHEN `--all` parses at least 142 paper claims on main's notes and surfaces the unlabelled numeric body links
- [x] #726 auditor severity and forced re-reads DONE WHEN the planted pilot, re-run on at least 2 notes, catches at least 15 of 18 at Blocking with at most 2 of at least 24 controls falsely flagged (met: 17 of 18, 0 of 24, §4.3.1)
- [ ] Measure #742's read-before-hold rule instead of trusting it: only 6 of 24 held controls had a body-section read (25 %, [12, 45]) and run D never fetched 2 (§4.3.1) DONE WHEN a transcript check reports, for each numeric claim the auditor lists under Audited:, whether its cited body section was read before the verdict, and the share is recorded on the next planted run
- [ ] Blind the answer keys from the auditor (#655): in #726 the keys sat in the session scratchpad that run D wrote into (§4.3.1) DONE WHEN the next planted run keeps its keys in a directory the auditor cannot list or write, or denies that path in the run's permissions, and the void check confirms no call named it
- [ ] #701 arXiv version pin DONE WHEN cite-check notes an unversioned or outdated arXiv link and checks the quote against the pinned version
- [ ] #732 and #556-#567, #597-#599 backfill DONE WHEN strict `--all` reports 0 problems on each note
- [x] #727 researcher names the claim's own targets (outcome-specific extraction, generic field list as the baseline) DONE WHEN the transcript measure over at least 10 new runs is recorded against 24 % [19, 29] (59 % [52, 65] over 25 runs, §2.1.1)
- [x] #728 extraction cards DONE WHEN checks A-C ship with tests and cards are scored on #726's 18 plants against the auditor alone (scored, not adopted: §4.4.2)
- [ ] Before any card rerun: check B skips note-local labels and compares number forms and rounding; a card records every number its paper's abstract states; the writer reads no pilot section of this note and not r2-audit-pilot.md DONE WHEN a rerun flags at most 3 of 24 controls by check B, counts the writer's and the readers' cost in its bar, and its writer transcript names no pilot section
- [ ] A card rerun scores natural (unkeyed) errors in both arms, not only plants (here the card arm caught Repo2Skill-Evo, Nygard and Fluri, which the cardless run held, two of them contaminated) DONE WHEN the rerun's protocol lists the natural errors known before the run and reports catches of them per arm
- [ ] Read Buscemi et al. 2006 ([Single data extraction generated more errors than double data extraction in systematic reviews](https://doi.org/10.1016/j.jclinepi.2005.11.010)) in full as the human base rate for a second extractor DONE WHEN §3.4 states its design, effect and time cost with a verbatim quote, and the blind reader's cost-benefit in §4.4.2 is restated against it
- [ ] #913 `dev lit read` writes its own receipt DONE WHEN a re-run of receipts_live.py over at least 10 runs with it installed reports the false section-note share beside 19 % [13, 26]
- [x] #729 read receipts as a note DONE WHEN the false-refusal rate over 10 researcher runs is recorded (26 of 138, 19 % [13, 26], over 13 runs: no FAIL, §4.2.2)
- [ ] #730 PDF-only share and parser head-to-head DONE WHEN at least 10 PDF-only papers are scored cell by cell
- [ ] #731 Table check and a table's own label DONE WHEN a prose quote naming "Table N" falls back to the full text with a note
- [ ] #736 unnumbered paragraph headings DONE WHEN a quote under one passes its numbered parent's locator
- [x] #740 Read TICK/STICK ([TICKing All the Boxes: Generated Checklists Improve LLM Evaluation and Generation](https://arxiv.org/abs/2410.03608)) in full DONE WHEN §3.6 and §5 state its effect size, task and setting with verbatim quotes, and say whether #727's wording must change (it need not: §3.6)
- [ ] Read van der Kuil et al. 2026 ([Using Human-LLM Disagreement to Improve Checklist-Based Quality Appraisal](https://arxiv.org/abs/2608.20385)), an LLM appraising research papers against a checklist and compared with experts, the setting closest to a researcher's read DONE WHEN §3.6 states its agreement figures and which item types disagree most, with section-located quotes, and says whether the researcher's open-question rule should change
- [ ] Read RLCF ([Checklists Are Better Than Reward Models For Aligning Language Models](https://arxiv.org/abs/2507.18624), Viswanathan et al. 2025) as a second source for instance-specific over fixed criteria DONE WHEN §3.6's Rubrics as Rewards bullet carries RLCF's effect size with a section-located quote, or records that it does not compare against fixed criteria
