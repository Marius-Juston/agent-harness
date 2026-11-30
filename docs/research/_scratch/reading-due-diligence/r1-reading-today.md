# r1: how the research agents read papers today, measured (#708)

Search coverage: discovery 2026-11-30: OK (openalex, s2 answered)

Scope: local Claude Code transcripts of `harness-ops:researcher` and `harness-ops:research-auditor` subagents (5
projects, anonymised H = this harness, P1-P4 = others; counts only), the 22 merged notes in `docs/research/` on main at
4c1da75, and a seeded sample of 15 merged claims checked against their papers' full text. Scripts, all in
[scripts/](scripts/): [transcripts.py](scripts/transcripts.py) (transcript counts), [merged_notes.py](scripts/merged_notes.py)
(cite-check's own claim parser over the notes, and the seed-708 sample), [tally.py](scripts/tally.py) (the `cite-check
docs/research/*.md` output saved as [citecheck_all_2026-11-30.txt](scripts/citecheck_all_2026-11-30.txt), and Wilson
intervals), [probe_claims.py](scripts/probe_claims.py) (looks up a claim's numbers and phrases in the paper's full
text through `dev lit`'s fetcher and cache).

## 0. Findings in one paragraph

Researchers mostly cite papers they have read only as an abstract. Across 38 researcher runs that cited arXiv or DOI
papers in a note, 61 of 256 newly cited papers (24 %, Wilson 95 % [19 %, 29 %]) had any full-text read in the same
run. 179 (70 %) had only an abstract or metadata read (`dev lit get`, `get_abstract`, a landing page), and 16 (6 %) had
no read at all (VERIFIED, [transcripts.py](scripts/transcripts.py)). Counting every full-text read that has no paper id
(a local PDF through `pdftotext`, a publisher page) as one more cited paper read in full gives an upper bound of 120/256
(47 %). In this repository the in-run full-text share is 2/36 (6 %). Full-text-read papers got a median of 2
distinct sections or passages; 29 of 61 got one (VERIFIED). On main, cite-check's own parser finds 135 SOURCED claims
that rest on a paper. 105 have no verbatim quote, 62 (46 %) name the abstract as their locator, 9 (7 %) name a section,
table or page, and only 7 (5 %) have a quote that cite-check looked up and found in the full text (VERIFIED,
[merged_notes.py](scripts/merged_notes.py), [tally.py](scripts/tally.py)). The #512 quote rule is strict only on
touched lines, so the other 128 are grandfathered. The rule has barely run on researcher work: in 272 cite-check runs
across 62 researcher transcripts there were 0 "quote not found", 0 "wrong section" and 0 "locator not in outline"
failures. Only one researcher run printed the per-note claim counts that #512 added (VERIFIED). So no data exists yet on
how researchers resolve quote failures. Auditors re-read less than they should: 15 of 35 auditor runs made no full-text
call and 28 of 35 made no section-level call (VERIFIED). In the seed-708 sample of 15 merged claims, checked against
the full text, 11 were supported, 3 only partly (wrong N from mixing up study phases, a statistic that answers a
different conditional, an abstract-level generalisation that half the results reverse) and 1 cites numbers its paper's
current version withdraws. That is 4/15 = 27 % not fully supported, Wilson 95 % [11 %, 52 %] (VERIFIED for the counts;
each judgement is mine, BELIEVED). Most errors are not invented numbers: they are context lost by stopping at the
abstract or one passage.

## 1. Transcript measurement: what researchers fetch before they cite

Method (VERIFIED, [transcripts.py](scripts/transcripts.py)): every subagent transcript whose `.meta.json` names
`harness-ops:researcher` (68 runs, 2026-10-21 to 2026-11-30; 54 issue mode, 14 round mode) or
`harness-ops:research-auditor` (35 runs), with tool calls deduplicated by id and this round's own in-flight #708 runs
excluded. A paper is *newly cited* when its arXiv id or DOI is a link target in a Write or Edit to a
`docs/research/*.md` file and was not already in a note the run read (an Edit's old text, a Read of the note). A
*full-text read* is `dev lit read --section`, `read_paper_section`, `get_paper_latex_section`, `search_paper_text`, a
`download_paper` that returned 2,000 characters or more, a WebFetch of a PDF or arXiv HTML page, or `pdftotext`. An
*abstract read* is `dev lit get`, `get_abstract`, or a WebFetch of an arXiv abs page. Outlines count apart.

| Slice | Runs | Newly cited | Full text in-run | Abstract / metadata only | No read in-run | Upper bound (id-less full reads) |
|---|---|---|---|---|---|---|
| All | 38 | 256 | 61 (24 %) | 179 (70 %) | 16 (6 %) | 120 (47 %) |
| Before #512 merged (start < 2026-11-20) | 32 | 225 | 57 (25 %) | 153 (68 %) | 15 (7 %) | 107 (48 %) |
| After (start >= 2026-11-20) | 6 | 31 | 4 (13 %) | 26 (84 %) | 1 (3 %) | 13 (42 %) |
| This repository only | 8 | 36 | 2 (6 %) | 34 (94 %) | 0 | 2 (6 %) |

- Per run, the median full-text share is 0.14. 18 of 38 runs read no cited paper in full, and 4 read every one
  (VERIFIED).
- Reading depth: a full-text-read cited paper got a median of 2 distinct sections or passages (mean 1.95, max 6), and
  29 of 61 got exactly one (VERIFIED). No run read a cited paper's outline without reading a section.
- Channel mix over all 68 researcher runs (deduplicated calls): 390 WebFetch calls to non-PDF pages, 117 abstract
  calls, 96 `dev lit get`, 129 `search_paper_text`, 59 section reads, 53 `pdftotext`, 48 PDF fetches, 33 outlines. 24
  of 68 runs made no full-text call at all (VERIFIED).
- `dev lit read` itself appears in very few transcripts: it shipped with #512 on 2026-11-19 (BELIEVED, from `git log`
  of `devkit/fulltext.py`), and the other projects pin earlier harness versions (ASSUMED), so the "after" slice is 6
  runs and mostly other projects.
- Caveat: a paper read in an earlier run (round mode, a lead's own reads) and cited in a later one counts as
  not read in-run. The 16 no-read citations and part of the abstract-only share may be that (BELIEVED). The upper
  bound covers id-less PDFs, not cross-run reads.

## 2. Research-auditor runs

(VERIFIED, [transcripts.py](scripts/transcripts.py)) 35 runs (2026-10-21 to 2026-11-20). All 35 ran cite-check. 15
made no full-text call of any kind. 28 made no section-level call (section read or passage search); their full-text
reads were whole PDFs through `pdftotext` (33 calls in 12 runs) or PDF fetches (13 calls in 7 runs). The median auditor
read 0 papers in full by id (most audit full reads are id-less PDFs, so this is a lower bound). The auditor prompt asks
for at least 8 sampled claims, each re-read in the cited section; at most 7 of 35 runs did section-level reads at all
(VERIFIED for the count; that the rest fell short of the prompt is BELIEVED, since a `pdftotext` read covers every
section).

## 3. The quote rule (#512) on merged notes and in transcripts

On main (VERIFIED, [merged_notes.py](scripts/merged_notes.py) runs `devkit.citecheck.claims` offline;
[tally.py](scripts/tally.py) reads the saved `uv run dev cite-check docs/research/*.md` output):

| Measure over the 135 SOURCED paper claims cite-check parses | Count |
|---|---|
| Verbatim quote present | 30 (22 %) |
| Locator is a section, table or page | 9 (7 %) |
| Locator is `abstract` | 62 (46 %); 35 of them numeric claims |
| `abstract-only` tag | 0 |
| `against:` line | 4 (3 %) |
| Quote looked up and found in the full text | 7 (5 %) |
| cite-check verdict | 0 problems: every quote-rule finding is a note on an untouched line (`--all` fails them) |

- Quote-rule findings on main, all downgraded to notes: no verbatim quote 105, no `against:` line 131, no locator 10,
  numeric or limitation claim on the abstract with the full text reachable 6, no full text and no `abstract-only` tag
  5, quote too short 2, locator not in the outline 1 (`architecture-grading.md:21` cites §10.1 of a paper whose HTML
  has no such section). Quote not found or quote in another section: 0 (VERIFIED,
  [tally.py](scripts/tally.py)).
- The parser misses most citations: the notes hold 309 arXiv or DOI links and 453 SOURCED labels, but only 135
  SOURCED claims are parsed as resting on a paper. 16 more links point to paper hosts that are neither arXiv nor DOI
  (ACL Anthology, OpenReview, publisher PDFs), which the quote rule never sees (VERIFIED,
  [merged_notes.py](scripts/merged_notes.py)). Why the other SOURCED labels go unparsed (label far from the link, or a
  docs or web source) was not broken down (gap).
- In transcripts: 272 cite-check runs in 62 of 68 researcher runs, with 16 "link text does not match the arXiv
  title" failures, 1 missing `against:` line, and 0 failures of any quote placement rule. Only one researcher run's
  last cite-check printed the per-note claim counts (1 claim, quoted, found in full text). Across every agent type
  since 2026-11-19, the quote-rule failures I found were all "no verbatim quote": 8 in builder runs and 3 in lead
  sessions fixing old notes (VERIFIED, [transcripts.py](scripts/transcripts.py); the builder and lead tally came from
  a one-off pass over all transcripts with the same regexes, BELIEVED). How researchers resolve a failed quote
  (re-read, reword or tag `abstract-only`) **cannot be measured yet: there are no episodes**.

## 4. Fidelity sample: merged claims against the full text

Method: `merged_notes.py --sample 16` draws 16 distinct (note, line, paper) claims with `random.Random(708)` from the
135. I checked 15. The 16th is a plain pointer ("can borrow AgentDojo's task and attack structure") with nothing to
check. For each, [probe_claims.py](scripts/probe_claims.py) looked up the claim's numbers and key phrases in the
paper's full text; I then read the sections that hold them. The verdict is my judgement (BELIEVED); the quotes are
checked by cite-check.

### 4.1 Not fully supported (4 of 15)

| Note:line | Failure | Evidence from the full text | Against |
|---|---|---|---|
| architecture-consolidation.md:33, "an RCT with 151 participants found no significant maintainability penalty" | Wrong N (two study phases mixed up), and a missing power limitation | "our realized sample size of 75 Phase 2 participants yields 80% power only for relatively large standardized mean differences" (SOURCED, [Echoes of AI: Investigating the Downstream Effects of AI Assistants on Software Maintainability](https://arxiv.org/abs/2507.00788), Borg et al. 2025, §6.4): the RCT is Phase 2 with 75 people; 151 is both phases, and the null rules out only large effects. `single-source` | against: "AI assistant code maintainability controlled experiment downstream evolution" → only the same study's journal version (Empirical Software Engineering 2026); no replication |
| decision-records-and-drift.md:186, "This matches 97% same-revision comment changes in human code" | Statistic answers a different conditional | "97% of comment changes are done in the same revision as the associated source code change" (SOURCED, [Do Code and Comments Co-Evolve? On the Relation between Source Code and Comment Changes](https://doi.org/10.1109/wcre.2007.21), Fluri et al. 2007, p. 1): P(same revision given a comment changed), while the note measures P(doc fixed given code invalidated it); the same paper finds "newly added code" barely gets commented. `single-source` | against: "code comment inconsistency co-evolution empirical" → a line of comment-inconsistency detectors (AAAI 2021, arXiv 2409.10781; titles only, not read); none read reports the note's conditional |
| semantic-code-search.md:113, "grep was generally more accurate than vector retrieval across a custom harness, Claude Code, Codex and Gemini CLI" | Generalisation taken from the abstract; the results reverse it for half the pairs | "Programmatic delivery reshuffles the comparison: programmatic vector exceeds programmatic grep on five of ten harness" (SOURCED, [Is Grep All You Need? How Agent Harnesses Reshape Agentic Search](https://arxiv.org/abs/2605.15184), Sen et al. 2026, §4.1.3): grep wins with inline results, not with file-based results. `single-source` | against: "programmatic" → in the paper's full text, the 5-of-10 reversal above; inline grep 83.6 to 93.1 % against vector 62.9 to 83.6 % on Chronos does support the inline half |
| software-discovery.md:68, "measured 4.62% to 6.10%, and found 127 invented names shared by all five models" | Superseded version: the paper's current version withdraws both numbers | "The universal set fell from the 127 names reported earlier to 104" (SOURCED, [The Range Shrinks, the Threat Remains: Re-evaluating LLM Package Hallucinations on the 2026 Frontier-Model Cohort](https://arxiv.org/abs/2605.17062), Churilov 2026, §7): the same section calls the earlier 4.62 to 6.10 % range not reproducible and gives 3.63 to 5.02 % of mentions. The note cites no version. `single-source` | against: "4.62" → in the current full text, only in §7's list of withdrawn earlier values |

### 4.2 Supported (11 of 15), with what the note left out

| Note:line | Verdict | Evidence | Against |
|---|---|---|---|
| decision-records-and-drift.md:173 (EA-Graph, Haiku p = 0.0156 in all seven worlds) | Supported; it omits that 0.0156 is the smallest p possible with 7 pairs | "With seven or eight non-tied pairs, the minimum attainable two-sided p is 0.0156" (SOURCED, [EA-Graph: Artifact-Anchored Verification Memory for Coding Agents under Upstream Drift](https://arxiv.org/abs/2608.04278), Hsu et al. 2026, §5.1) `single-source` | against: "ceiling" → in the full text, Sonnet contrasts non-significant, as the note says |
| semantic-code-search.md:112 (structural index: "effect sizes not in the abstract") | Supported, but it stopped at the abstract: the effect sizes are in §1 | "the index moves View B acc@5 from 44.3% to 84.5% across seeds" (SOURCED, [Code Isn't Memory: A Structural Codebase Index Inside a Coding Agent](https://arxiv.org/abs/2606.22417), Bhola et al. 2026, §1); 91 instances, and the harness is the authors' own `single-source` | against: "grep" → in the full text, the index only matches or modestly beats the agentic-grep harness on resolve (p = 0.087), as the note says |
| software-discovery.md:150 (Spracklen: 43 % of hallucinations repeat in all 10 re-prompts) | Supported | "43% of hallucinated packages were repeated in all 10 queries" (SOURCED, [We Have a Package for You! A Comprehensive Analysis of Package Hallucinations by Code Generating LLMs](https://arxiv.org/abs/2406.10279), Spracklen et al. 2024, §5.3) `single-source` | against: "did not repeat" → in the full text, 39 % never repeated, which the note leaves out |
| harness-efficiency.md:80 (review stage 59.4 % of tokens, 30 ChatDev tasks, GPT-5) | Supported | "The Code Review phase is the largest consumer, responsible for an average of 59.4% of tokens across all 30 tasks" (SOURCED, [Tokenomics: Quantifying Where Tokens Are Used in Agentic Software Engineering](https://arxiv.org/abs/2601.14470), Salim et al. 2026, §3.1) `single-source` | against: "standard deviation" → in the full text, error bars shown, no contrary result |
| issue-pr-automation.md:115 (lexical REP beats deep methods; GitHub hardest) | Supported | "the existing approaches do not perform as well on GitHub as they do on Bugzilla and Jira" (SOURCED, [Duplicate Bug Report Detection: How Far Are We?](https://arxiv.org/abs/2212.00548), Zhang et al. 2022, §9) `single-source` | against: "outperform" → in the full text, REP beats deep models by 22.3 % RR@10 on most projects, not all |
| harness-efficiency.md:142 (a higher-priced model can cost less on long tool-heavy sessions) | Supported for the cited clause; the "2.0x break-even" in the same cell is not in the paper (BELIEVED: the note's own r2 simulation) | "With eighteen tool steps per turn the highest-priced model becomes cheaper than Opus 5 above 71k tokens of context" (SOURCED, [Harness Tokenomics: A Router for the Enterprise Agentic Control Plane](https://arxiv.org/abs/2609.28919), Kwartler et al. 2026, §4.3) `single-source` | against: "2.0x" → in the full text, nothing; "break-even" only for the tool-step crossover, no 2.0x figure |
| software-discovery.md:126 (ColBERTv2 below BM25 on tool retrieval) | Supported | "such as ColBERT, even underperform compared to simple lexical-based matching approaches like BM25" (SOURCED, [Retrieval Models Aren't Tool-Savvy: Benchmarking Tool Retrieval for Large Language Models](https://arxiv.org/abs/2503.01763), Shi et al. 2025, §6.1) `single-source` | against: "Colbert" → in the table rows, ColBERT beats BM25 on one subset (N@10 22.40 vs 18.98) but not on average |
| gate-speed.md:88 (file-level RTS missed 0 to 2 % of mutation faults) | Supported; it omits 16 to 24 % at line level and 3 projects | "The high missed fault rate at the line-level granularity is related to the selected basic mutation approach" (SOURCED, [Regression Test Selection Tool for Python in Continuous Integration Process](https://doi.org/10.1109/saner50967.2021.00077), Kauhanen et al. 2021, p. 1) `single-source` | against: "mutation" → in the full text, the file-level figure holds |
| software-discovery.md:142 (Scorecard adoption: 5.2 fewer vulnerabilities, 145K npm packages) | Supported | "with ATE indicating 5.2 fewer vulnerabilities" (SOURCED, [Assumptions to Evidence: Evaluating Security Practices Adoption and Their Impact on Outcomes in the npm Ecosystem](https://arxiv.org/abs/2504.14026), Zahan et al. 2025, §5.2) `single-source` | against: "confounding" → in the full text, the authors note the plot alone does not control confounding; the PSM estimate does |
| software-discovery.md:176 (97.1 % of 856 MCP tools have a smell) | Supported | "97.1% of tool descriptions contain at least one smell" (SOURCED, [Model Context Protocol (MCP) Tool Descriptions Are Smelly! Towards Improving AI Agent Efficiency with Augmented MCP Tool Descriptions](https://arxiv.org/abs/2602.14878), Hasan et al. 2026, §Introduction) `single-source` | against: "856" → in the full text, 856 tools on 103 servers, as the note says |
| harness-gap-survey.md:43 (496 of 519 flagged workflows exploitable, across 13,392) | Supported | "TaintAWI reports 519 potential AWI vulnerabilities, confirms 496 exploitable cases with 95.6% precision" (SOURCED, [Demystifying and Detecting Agentic Workflow Injection Vulnerabilities in GitHub Actions](https://arxiv.org/abs/2605.07135), Wang et al. 2026, §Introduction) `single-source` | against: "false positives" → in the full text, 23, matching 519 minus 496 |

Two neighbours on sampled lines, also checked, are supported: 66.9 % injection success on Claude Code with
DeepSeek and Qwen backbones (decision-records-and-drift.md:173, Table 1 of arXiv 2609.13889), and the STALE numbers
(55.2 %, 68.0 %) on the same line. The note glosses 55.2 % "overall accuracy" as recognising an invalidated memory, a
loose paraphrase (BELIEVED).

## 5. Failure taxonomy with counts

| # | Failure | Where measured | Count | Label |
|---|---|---|---|---|
| F1 | Cited from the abstract or metadata only, no full-text read in the run | transcripts | 179 of 256 newly cited papers (70 %); at least 120 once every id-less full read is credited | VERIFIED |
| F2 | Cited with no read of that paper in the run | transcripts | 16 of 256 (6 %) | VERIFIED |
| F3 | Full text read, but one passage only | transcripts | 29 of 61 full-text-read papers | VERIFIED |
| F4 | Auditor made no section-level re-read | transcripts | 28 of 35 auditor runs (15 with no full-text call) | VERIFIED |
| F5 | SOURCED paper claim with no verbatim quote | notes on main | 105 of 135 | VERIFIED |
| F6 | Claim located in the abstract | notes on main | 62 of 135 (35 numeric) | VERIFIED |
| F7 | Missing, made-up or too-short locator or quote | notes on main | no locator 10, not in outline 1, too short 2 | VERIFIED |
| F8 | Grandfathered: never checked against the full text | notes on main | 128 of 135 (7 checked) | VERIFIED |
| F9 | Invisible to the quote rule (not an arXiv or DOI link, or not parsed as a claim) | notes on main | 16 paper links on other hosts; 309 arXiv/DOI links but 135 parsed claims | VERIFIED |
| F10 | Wrong N or population (study phases mixed up) | sample of 15 | 1 | BELIEVED |
| F11 | Statistic answers a different conditional or question | sample of 15 | 1 | BELIEVED |
| F12 | Abstract-level generalisation that the results section qualifies or reverses | sample of 15 | 1 | BELIEVED |
| F13 | Superseded paper version (numbers withdrawn, version not pinned) | sample of 15 | 1 | BELIEVED |
| F14 | Correct but shallow: a limitation or effect size in the full text left out (min-p floor, effect sizes, 39 % non-repeat, line-level rate, unattributed figure) | sample of 15 | 5 of the 11 supported | BELIEVED |
| F15 | Link text does not match the paper's title | transcripts | 16 cite-check failures in researcher runs | VERIFIED |

What the sample did **not** find: no invented number and no claim its paper contradicts outright (0 of 15; with N =
15 the Wilson 95 % upper bound is about 20 %, VERIFIED by [tally.py](scripts/tally.py)'s formula). Every failure is
lost context (F10 to F14). Each traces to stopping at the abstract or one passage (F1, F3), which the current checks
(F5 to F9) would not catch even when strict: a verbatim quote in the right section can still be used for the wrong
conditional (F11) or the wrong study phase (F10) (BELIEVED).

## 6. What this means for #708's mechanisms (BELIEVED, for the synthesis)

- A read receipt (cite-check requires that the cited section was fetched) targets F1 to F3 directly. On today's
  numbers it would block about 70 % of new citations, so it needs the `abstract-only` path to stay cheap.
- Ending the grandfathering (F8) means 105 quotes to add across 19 notes. The `--all` mode already exists, so this is
  a backfill issue, not a code change.
- A claim-to-quote entailment check or an extraction card (N, population, conditional, version) targets F10 to F13,
  which a placement check cannot see. Version pinning (`arXiv:2605.17062v3`) would have caught F13.
- Auditor depth (F4) is a prompt-compliance gap: the current prompt already asks for section re-reads.

## Open gaps

- No resolution data: researchers have produced no quote-placement failures since #512, so re-read vs reword vs
  `abstract-only` cannot be measured. Re-measure after the next 10 researcher runs on #512-era harness versions.
- Cross-run reads (round-mode scratch reads, the lead's reads) are not linked to later citations; F1 may be
  overstated for synthesis runs.
- Why 318 of 453 SOURCED labels on main are not parsed as paper claims (web or docs sources, or a label far from its
  link) was not broken down.
- The fidelity sample is 15 claims from one repository's notes; the other projects' notes were not sampled (private).
- Auditor verdicts (how many Blocking findings were source-support findings) were not counted from PR reviews.

## Sources fetched

Full text through `dev lit` (arXiv HTML, CORE PDFs): arXiv 2507.00788, 2605.15184, 2605.17062, 2608.04278, 2606.22417,
2406.10279, 2601.14470, 2212.00548, 2609.28919, 2503.01763, 2504.14026, 2602.14878, 2605.07135, 2609.13889, 2605.06527;
DOIs 10.1109/wcre.2007.21, 10.1109/saner50967.2021.00077. Repository code read: `devkit/citecheck.py` (claims,
check_quotes, _judge, _placed), `devkit/fulltext.py` (LOCATOR, locate), `plugins/harness-ops/agents/researcher.md`,
`research-auditor.md`.
