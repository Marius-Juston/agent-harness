# r2 (G1): proof of reading. Read receipts, designed and replayed (#708)

Search coverage: discovery 2026-11-30: OK, partial (s2 down; openalex answered)

Scope: G1 from [gaps-r1.md](gaps-r1.md). (a) what a read receipt would hold, where it is written and how cite-check
would require it; (b) a replay of the researcher transcripts under receipt rules, and r1's four failing merged claims;
(c) how receipts are gamed and what closes each route; (d) the backfill: `dev cite-check --all` over every merged note,
counted by class, and why the parser sees 135 claims for 309 paper links; (e) cost in tokens and friction. Run from the
#708 worktree at 4c1da75; main has since moved to 06b106a, which changes only `research-auditor.md` among the files
used here (VERIFIED, `git diff --stat`). Scripts are in [scripts/](scripts/). Only counts and anonymised projects are
reported, as in r1.

- [receipts_replay.py](scripts/receipts_replay.py) replays the 68 researcher transcripts. For each SOURCED paper claim
  a run wrote, it lists the receipts the run held at the moment of writing.
- [backfill.py](scripts/backfill.py) judges every merged claim with the strict rule and sizes the reading a fix needs.
- [link_gap.py](scripts/link_gap.py) gives the 309 vs 135 breakdown.
- [cost.py](scripts/cost.py) reads token use and read sizes from the transcripts' usage records.
- [version_drift.py](scripts/version_drift.py) checks r1's superseded-version case.
- The saved strict output is [citecheck_all_strict_2026-11-30.txt](scripts/citecheck_all_strict_2026-11-30.txt).

## 0. Findings in one paragraph

A receipt is cheap to collect but proves less than it seems. A plugin `PostToolUse` hook can log every paper read
(arxiv MCP, `dev lit read`, WebFetch, `pdftotext`) from subagents too, at about 10 ms a call and 0 context tokens.
The case for it is weak, for three reasons:
- **The quote check is already a content receipt where full text is reachable.** In the replay, 58 of 66 quoted claims
  had their quote in a tool result the run received. Of those with a reachable full text, 2 of 37 received quotes are
  not in it. Of the 6 quotes no tool ever returned, 5 are not in it (VERIFIED). cite-check's existing quote rule
  already fails those 5.
- **Receipts would have flagged none of r1's four errors directly** (0 of 4, BELIEVED). One (the 97 % conditional)
  came from a correctly quoted sentence. One (the superseded version) was correct when written: v3 was current on
  2026-10-13 and v4 withdrew the numbers on 2026-11-09 (VERIFIED). Only one of the four was written inside the
  transcript window: the grep claim, written after reading only the abstract. Its classifier context was empty, so
  cite-check treated it as a plain claim and accepted the abstract.
- **The section receipt is what no run has.** Among written claims whose locator names a section, table or page,
  0 of 18 had a read of that section. Only 20 of 186 claims had any read that served the paper's own text (11 %); the
  rest were passage searches, WebFetch summaries (median 931 characters) or abstracts.

The holes that let r1's errors through are the parser and the grandfathering, not the absence of receipts. Strict
`--all` over main fails 129 of 135 parsed claims on the quote rule and 131 on the `against:` rule. Only 4 of 135 pass
every rule. The parser misses 80 body citations of papers, 66 of them next to numbers. Of these, 7 are dropped by a
`; SOURCED` split and 73 carry no label of their own. 14 parsed claims have an empty classifier context, so a
numeric claim on the abstract is waved through (VERIFIED). Recommended order:
1. Fix the parser. It is code-only, and two of the three fixes are one line each.
2. Backfill with `--all`: about 280 k tokens of reads and searches. This alone catches the superseded version,
   because the v3 phrases are absent from today's full text (VERIFIED).
3. Add a version note to cite-check: 0 extra API calls.
4. Add receipts last, as a note first. Their unique value is to:
   - give a checkable text for the 21 of 58 received quotes on papers `dev lit` cannot fetch;
   - prove a whole section was in context, not a passage.

   Their friction is high: about 89 % of new claims would need a new read at first check. That is about 11 k context
   tokens a run, roughly 5 % of a median run's cache writes (BELIEVED estimate from VERIFIED inputs).

## 1. What a receipt holds, where, and how cite-check would use it (a)

### 1.1 Capture points: one hook covers all of them

Claude Code runs plugin hooks inside subagents. For a tool call, the hook gets the arguments, the result and the
subagent's identity:

> "Hooks from settings files, managed policy settings, and plugins also run inside" subagents, and "the input carries
> the `agent_id` and `agent_type`" (SOURCED, [Hooks reference](https://code.claude.com/docs/en/hooks), Anthropic,
> §Hook locations; via context7 2026-11-30)

`PostToolUse` input holds `tool_input` and `tool_response`. For MCP tools it also holds `mcp_server`, and every hook
gets `session_id`, `transcript_path` and `cwd` (SOURCED, same page, §PostToolUse input and §Common input fields).
MCP tools match `mcp__<server>__.*` (SOURCED, same page). The harness already runs a `PostToolUse` hook on
`Edit|Write` (`lint_after_edit.py`), so a second one, `read_receipt.py` on `Bash|WebFetch|mcp__arxiv__.*`, fits the
existing pattern (VERIFIED, `plugins/harness-ops/hooks/hooks.json`). A Python hook starts in about 0.01 s on this
machine (VERIFIED, `/usr/bin/time python3 -I -c 'import json,…'`, 3 runs). A hook that writes a log and prints nothing
adds no context tokens (BELIEVED: only hook output that returns `additionalContext` reaches the model).

| Channel | What the hook sees | Receipt kind it can give | Share of reads today (VERIFIED, [cost.py](scripts/cost.py), 68 runs) |
|---|---|---|---|
| `dev lit read <id> --section S` (Bash) | the command and its stdout: the section as served, or a truncated part if piped | section (paper id, heading, chars served) | 59 section reads in all, across `dev lit read`, `read_paper_section` and `get_paper_latex_section`; 3 piped to `head`/`sed`/`cut` |
| arxiv MCP `read_paper_section`, `get_paper_latex_section` | `paper_id`, `section_id`, the text returned | section | the same 59 (29 set `max_chars`; whether any were cut is not in the result, unmeasured) |
| arxiv MCP `read_paper`, `get_paper_latex`, `download_paper` (≥ 2,000 chars) | the whole text | whole (covers every section) | rare in researcher runs |
| arxiv MCP `search_paper_text` | the query and the passages | passage (content only) | 114 results, median 3,992 chars |
| WebFetch of a PDF or arXiv HTML | the URL and a small model's answer to the agent's prompt | none: the answer is a summary, not the text | 44 results, median 931 chars |
| `pdftotext` (Bash) | stdout, usually filtered by `grep`/`head` | content only; no paper id in 2/3 of r1's cases | 51 results, median 2,340 chars |
| `dev lit get`, `get_abstract`, arXiv abs pages | abstract and metadata | abstract | 111 + 95 results |

The WebFetch tool is described as one that "answers `prompt` against it using a small fast model" (SOURCED,
WebFetch tool description in this session's tool list). The measured median of 931 characters returned for PDF
fetches fits a summary rather than a paper text (VERIFIED). So a WebFetch can never back a section receipt.

### 1.2 Record and store

A receipt holds one line per read:
- the branch (from `git -C <cwd> branch --show-current`);
- `session_id`, `agent_type` and `tool_use_id`;
- the time;
- the paper id, normalised as `transcripts.norm_id` does;
- the channel and the section requested;
- the heading served (for `dev lit read` and the MCP, the first line of the result);
- the characters served;
- the SHA-256 of the served text, and the text itself, zstd-compressed.

It lives in `<git-common-dir>/devkit/receipts/<branch>.jsonl`, beside `dev lit`'s caches and shared by every worktree
of the branch (ASSUMED design; `state_dir` already resolves there, VERIFIED in `devkit/paths.py` use by
`lit.client`). The log is kept per branch, not per session, for two reasons:
- the lead's and the round-mode subagents' reads must count for the issue-mode researcher who cites them;
- r1 found cross-run reads to be the main reason its abstract-only share may be overstated.

Storing the served text costs about 4 kB a section read (VERIFIED median). It gives cite-check a second text source:
21 of 58 received quotes in the replay were on papers `dev lit` cannot fetch (VERIFIED). With the receipt's text,
those quotes become checkable locally. They pass today only as `abstract-only` or as unverified notes.

### 1.3 The cite-check rule

For a SOURCED paper claim on a changed line (and every claim under `--all`), cite-check would demand a receipt on the
branch:
- **Locator `abstract`:** any read of the paper. The existing kind rule still refuses numeric, method and limitation
  claims on the abstract when the full text is reachable.
- **Section locator:** a section or whole-text receipt for the same paper whose heading is the locator or its parent
  (§3 covers §3.2; roman and arabic numbering treated alike). It must serve at least 80 % of the characters of that
  section in `dev lit`'s full text, so a `| head` read does not count. It must also contain the quote.
- **Table, figure or page locator:** a whole-text receipt, or a section receipt containing the quote.
- **No receipt:** in CI, a note, because receipts are local and CI has neither transcripts nor the log. Locally
  (`dev cite-check`, the builder completion gate, `dev pr`) it is a problem. `dev pr` prints the receipt coverage
  (claims, claims with a section receipt) in the PR body for the research-auditor.

This is a design, not tested code (BELIEVED). The 80 % floor is ASSUMED: no data exists on partial section reads
beyond the 3 piped reads counted above.

## 2. Replay: would receipts have been there, and would they have caught r1's errors? (b)

### 2.1 Claim-level replay

Method ([receipts_replay.py](scripts/receipts_replay.py), VERIFIED):
- Runs: the 68 researcher transcripts of r1 (#708's own runs excluded).
- Claims: every Write content or Edit `new_string` to `docs/research/*.md`, put through cite-check's own `claims()`
  parser. A claim counts when it is on a paper not already in a note the run had read.
- Receipts: the reads before that call in the same run. This is a per-run lower bound, since cross-run reads are not
  credited.

| Measure (186 SOURCED paper claims on newly cited papers, 32 runs) | Count |
|---|---|
| any full-text read of the paper (section, whole, passage search, PDF fetch, `pdftotext`) | 50 (27 %) |
| a read that served the paper's own text (section, whole, `pdftotext`; not a summary or a passage) | 20 (11 %) |
| locator given | 78 (42 %); `abstract` 60, section/table/page 18 |
| locator `abstract` with a read of the paper before writing | 57 of 60 |
| **section, table or page locator with a receipt for that section** | **0 of 18** |
| section, table or page locator whose quote appeared in some tool result | 8 of 18 |
| quoted | 66 (35 %) |
| quote appeared in a tool result the run received (a content receipt) | 58 of 66 (88 %) |
| quote in no tool result and not in the run's prompt | 8 of 66 |

**Content receipts versus the quote check.** I looked each quote up in the full text that `dev lit` serves today:

| | quote in the full text | quote not in it | no full text reachable |
|---|---|---|---|
| received in a tool result | 35 | 2 | 21 |
| never received | 1 | 5 | 2 |

5 of 6 never-received quotes with a reachable text are not in it, against 2 of 37 received ones (Fisher exact,
one-sided p = 0.0001; VERIFIED counts). By my reading of the 5, they are:
- 1 parser artefact: two quotation marks around a phrase that is no quote;
- 1 probable rendering mismatch: an exponent written as `2^32`;
- 3 paraphrases or edited fragments presented as verbatim.

These judgements are BELIEVED; N is small.

So a never-received quote is a strong warning sign, but cite-check's quote rule already fails 5 of those 6 when the
full text is reachable. A content receipt adds a signal only for the 2 never-received quotes on unreachable papers.
Its larger use is the reverse: the 21 received quotes on unreachable papers become checkable against the receipt's
stored text.

**Section receipts are what is missing.** The 18 section-located claims rested on passage searches (`search_paper_text`
queries) or on reads of other sections. Examples are citing §2.3 after reading §7 and §4.3, or §III after reading §5.
One cites "section IV" after reading MCP section 4, which a roman-to-arabic match would credit. None had the cited
section served (VERIFIED). Under the §1.3 rule, every one of the 18 would be refused at the first cite-check. So would
any numeric claim without a served read: 166 of 186 claims lack one.

### 2.2 r1's four failing claims

Origins from `git log -S` on the claim text, and the reads from the transcript where one exists (VERIFIED):

| Claim (r1 §4.1) | Written | Writing run's reads of the paper | `--all` today | Would a receipt rule have flagged it? | What does catch it |
|---|---|---|---|---|---|
| architecture-consolidation.md:33, RCT "151 participants" (wrong N) | 2026-10-12, 45627de (before the transcript window) | not in transcripts | FAIL: no verbatim quote | It would have forced a section read, since the claim is numeric with no locator. Whether that read would have found the Phase 2 N of 75 depends on the section chosen (BELIEVED) | the strict quote rule forces the same read; an extraction card asking "N per arm, per phase" (G3) |
| decision-records-and-drift.md:186, "97% same-revision" (wrong conditional) | 2026-10-19, c33ef9d (before the window) | not in transcripts | FAIL: no verbatim quote | No. The 97 % sentence is real and on p. 1, so a receipt for p. 1 passes (BELIEVED) | neither rule: the quote is true and the misuse is semantic. A blind second reader or a claim-to-quote check (G2) |
| semantic-code-search.md:113, grep "generally more accurate" (abstract over-generalisation) | 2026-11-19, 31c0bd2; researcher run on 2026-11-19 | one abstract read, no full text | FAIL: no verbatim quote | No, as cite-check stands. The locator is `abstract` and the classifier sees an empty context (§4.3), so the claim is "plain" and an abstract read satisfies it. With the classifier fixed, the claim ("on 116 LongMemEval questions") is numeric and needs a section read (VERIFIED for the classification; that the reader would reach §4.1.3 is BELIEVED) | classifier fix plus the existing kind rule |
| software-discovery.md:68, "4.62% to 6.10%", "127" (superseded version) | 2026-10-13, 39187e9 (before the window) | not in transcripts | FAIL: no verbatim quote | No: v3, the version current when the note was written, carried both numbers | the strict quote rule on today's text, or a version note (§2.3) |

On the version facts:
- arXiv lists v1 2026-05-16, v2 2026-06-11, v3 2026-08-09 and v4 2026-11-09 (VERIFIED: abs page fetched 2026-11-30,
  [The Range Shrinks, the Threat Remains: Re-evaluating LLM Package Hallucinations on the 2026 Frontier-Model Cohort](https://arxiv.org/abs/2605.17062)).
- The v3 abstract has both of the note's numbers, and the v4 abstract replaces them with 3.6-5.0 % of mentions and
  104 names (VERIFIED, via WebFetch of the v3 and v4 abs pages; the small-model extraction is the weak link).

Tally: receipts would have flagged 0 of 4 directly. Two would have been forced into a read (151, and grep once the
classifier is fixed), but the strict quote rule forces the same reads without receipts. The superseded version is
caught by the quote check. The wrong conditional is caught by neither (BELIEVED, one rater, as in r1).

### 2.3 Version drift needs no receipt

[version_drift.py](scripts/version_drift.py) checks the v3 abstract's two phrases against the full text `dev lit`
serves today (v4, PDF, 8,542 words), using cite-check's own matcher. Both are absent. "127" appears only in the
Abstract, §1 and "§7 What Changed Since Earlier Versions", and "4.62" only in §7 (VERIFIED). So a quoted v3 claim fails
`--all` with "quote not found" once the 14-day full-text cache expires.

A cheaper, earlier signal is available too. cite-check already queries the arXiv API for every cited id, and its
parser strips the version from each entry id (`.rsplit("/", 1)[-1].split("v")[0]` in `arxiv_titles`, VERIFIED). The
API's entry id carries the version (BELIEVED from that code). Recording it costs no extra call. A cited `vN`
(`abs/2605.17062v3`), or the version a receipt read, can then be compared with the latest, giving a note: "cites v3;
v4 since 2026-11-09".

## 3. Gaming and what closes it (c)

| Route | Closed by | Residual |
|---|---|---|
| Read one section, cite anything in the paper | the receipt names a heading, and the claim's locator must be that heading or a subsection of it (§1.3) | none for section claims; abstract claims stay open unless the kind rule catches them |
| Read section A, cite section B | the same heading match; the quote must also be in the receipt's served text | none |
| Passage search (`search_paper_text`, `grep` on `pdftotext`) in place of a section read | a passage is a content receipt, not a section receipt | the agent sees about 4 kB around a hit. r1's lost-context errors (phase, conditional) come from exactly this |
| `dev lit read … \| head -c 1800`, `max_chars` | the hook logs the characters actually returned; under 80 % of the section, no section receipt | the 80 % floor is ASSUMED |
| Read every section into a file, then grep | the hook sees only what reached the model (the grep output), so no section receipt | none |
| Dump every section into context unread | nothing: that is reading, at a token cost | attention is not provable |
| Quote from memory or from the lead's paraphrase | the content check: the quote is in no received text. 8 of 66 in the replay; 5 of the 6 checkable ones were not in the paper | none |
| Hand-write or edit the receipt log | the log lives in the git common dir, written only by the hook; add its path to `guard_bash`/`edit_guard` denials | an agent with shell access can still forge it. The threat model is a lazy agent, not an adversary, and attestation is an open problem in the literature (below) |
| Abstract locator on a numeric claim | the existing kind rule, once the classifier sees the claim's words (§4.3) | plain comparative claims ("generally more accurate") stay legal on the abstract |
| A true quote used for a different conditional, phase or population | not closable by any receipt | a second reader or a claim-to-quote check (G2, G3) |

The literature draws the same line:

> "Declared edges are agent self-reports, such as a generated citation, and are the weakest" (SOURCED,
> [From Agent Traces to Trust: A Survey of Evidence Tracing and Execution Provenance in LLM Agents](https://arxiv.org/abs/2606.04990),
> Wang et al. 2026, TMLR, §2.1) `single-source`
> against: "LLM cites passage it did not retrieve unsupported citation context attribution trace" → no study that
> gates citations on an instrumented read log, and none that contradicts the survey's ranking of declared edges

The same survey contrasts these with harness-instrumented edges that are "reproducible from the log alone". On what a
log can prove, it says "attestation should not be read as evidence of correctness" (SOURCED,
[From Agent Traces to Trust: A Survey of Evidence Tracing and Execution Provenance in LLM Agents](https://arxiv.org/abs/2606.04990),
Wang et al. 2026, TMLR, §7.6) `single-source`.
against: "LLM cites passage it did not retrieve unsupported citation context attribution trace" → `dev lit search`
found surveys and benchmarks of citation fidelity (Verified Misguidance, arXiv 2605.28565; CiteSpectrum, EMNLP 2026;
titles only, not read), but no study that gates citations on an instrumented read log. Nothing found contradicts the
survey.

A receipt is an instrumented edge ("this text was served to this agent"). A citation's support for its claim stays an
inferred edge. Receipts move "did it read" from declared to instrumented. They do not move "did it use it correctly"
(BELIEVED).

## 4. The backfill: strict `--all` over every merged note (d)

### 4.1 What fails, by class

`uv run dev cite-check --all` over the 22 merged notes returned "904 citations in 22 note(s), 260 problem(s)" with
exit 1 (VERIFIED, [citecheck_all_strict_2026-11-30.txt](scripts/citecheck_all_strict_2026-11-30.txt)). It reports the
first quote-rule problem per claim plus the `against:` problem.
[backfill.py](scripts/backfill.py) re-judges each of the 135 parsed claims once:

| Outcome per claim (first failing rule) | Claims | Fix needs |
|---|---|---|
| no verbatim quote | 105 | a read: 91 have a reachable full text, 14 do not |
| no locator | 10 | a read of the outline at least |
| numeric, method or limitation claim on the abstract, full text reachable | 6 | a section read |
| no full text, not tagged `abstract-only` | 5 | the tag, or a local PDF (with receipts: the receipt's text) |
| quote too short | 2 | a longer quote |
| locator not in the outline (`architecture-grading.md:21`, §10.1) | 1 | the right section |
| passes the quote rule | 6 | nothing |
| **well-formed `against:` line** | **4 of 135** | 131 searches |
| **passes every `--all` rule** | **4 of 135** | |

Of the 105 claims without a quote:
- 47 locate the abstract.
- 102 have a number on their first line.
- cite-check's classifier calls 68 numeric, 2 limitation and 35 plain. The 35 could be fixed from the abstract; the
  rest need a section.

The 135 claims rest on 116 distinct papers. 94 of them have a failing claim and a reachable full text, and 20 have
none (VERIFIED).

### 4.2 Why 135 claims for 309 links

[link_gap.py](scripts/link_gap.py) replays `claims()` with the reason each arXiv or DOI link is kept or dropped
(VERIFIED):

| Fate of the 309 arXiv/DOI link occurrences | Count |
|---|---|
| parsed: SOURCED in the link's own segment | 92 |
| parsed: the block's only label is SOURCED | 43 |
| dropped: in a Sources/References list with no label (a bibliography entry, correctly skipped) | 90 |
| dropped: body text, no label anywhere in the block | 36 |
| dropped: body text, the block has 2 or 3 labels and none in the link's segment | 44 |
| dropped: labelled VERIFIED or BELIEVED | 4 |

Of the 80 unlabelled body links, 66 are preceded by a number (years removed) and 20 sit next to a quotation, so they
are claims that escape every quote rule. Examples:
- a "93.5% precision" claim with only the link;
- a reward-hacking "23.6% to 5.3%" claim with an `abstract` locator but no label in its parenthesis.

Seven are a parser bug. `(Author 2026, <title link>, Tables 2 and 4; SOURCED)` splits at `;`, so the label falls into
a segment of its own. A minimal test gives 0 claims with `; SOURCED`, 1 with `, SOURCED` and 0 with no label (VERIFIED,
`uv run python -c` over three one-line notes).

Of the 453 SOURCED labels:
- 133 sit in a segment with an arXiv/DOI link.
- 127 attach to web pages or docs.
- 46 attach to GitHub repositories. Correction at synthesis: the substring test also counted `docs.github.com` and
  other GitHub subdomains. With the host compared exactly (the CodeQL fix in link_gap.py), 20 of the 46 move to web
  pages or docs: 26 repositories and 147 web pages or docs (VERIFIED, same script, same tree).
- 3 attach to papers on other hosts (ACL Anthology, OpenReview, publisher PDFs), which the quote rule never sees.
- 144 have no link in their segment: a file, a round, a legend, or a link elsewhere in the block (VERIFIED).

### 4.3 A classifier gap

`Claim.kind()` reads `Claim.context`, which is the quote plus the text before the citation's parenthesis. When the link
opens the sentence and the claim follows it (`<title link> (Sen et al., 2026): on 116 … SOURCED (abstract)`), the
context is empty, so the claim is "plain" and the abstract rule never fires. 14 of 135 parsed claims have an empty
context; 9 of them locate the abstract, and all 14 lines hold a number (VERIFIED, [backfill.py](scripts/backfill.py)).
r1's grep over-generalisation is one of them.

### 4.4 Cost of the backfill

All figures are VERIFIED sizes, converted at about 4 characters or 0.75 words a token (ASSUMED ratio):
- **Section reads.** 98 distinct (paper, locator) pairs need a read. At the median numbered top-level section of
  those papers (685 words; p75 1,214; p90 2,160; n = 605 sections), that is about 89 k tokens.
- **Outlines.** 94 papers at about 0.7 k tokens each (median outline 2,767 chars) come to about 66 k tokens.
- **`against:` searches.** 131 searches at about 0.95 k tokens each (median `dev lit search` output 3,777 chars) come
  to about 124 k tokens.

Total: about 280 k tokens of tool output. That is about 1.3 times a median researcher run's cache writes (209 k,
below). It amounts to one or two issue-mode runs over the 19 notes, or five runs of about four notes each so that
context stays small (BELIEVED).

## 5. Cost and friction of receipts for new work (e)

Token use per researcher run, from the transcripts' own usage records ([cost.py](scripts/cost.py), 68 runs, VERIFIED):

| Per run | Median | IQR |
|---|---|---|
| input tokens processed (input + cache writes + cache reads) | 13.5 M | 6.2 M to 26.1 M |
| cache writes (new context) | 209 k | 159 k to 342 k |
| context at the last message | 179 k | 134 k to 250 k |
| output tokens | 75 k | 50 k to 121 k |
| one section read returned | 4,040 chars (about 1.0 k tokens) | 2,299 to 6,477 chars |
| one passage search returned | 3,992 chars | 1,882 to 6,969 |

Friction:
- **Refusals.** Under §1.3, 166 of 186 replayed claims (89 %) had no served read of their paper. All 18 section-located
  claims lacked their section. Each would be refused at the first cite-check and need about one outline plus 1.5
  section reads.
- **New context.** At 5.8 newly cited papers a run, that is about 5.8 × (0.7 k + 1.5 k) ≈ 13 k tokens. Netting out the
  20 claims that already had a served read gives about 11 k tokens: about 5 % of median cache writes and 6 % of the
  final context.
- **Processed tokens.** Each added token is re-read on later turns at cache price. A mid-run addition is re-read for
  about half the remaining turns: roughly +0.4 to 0.8 M processed tokens, 3-6 % of the median (BELIEVED order of
  magnitude).
- **Hook overhead.** About 0.01 s of startup per matched call (VERIFIED) and 0 context tokens.

More reading is not free in accuracy either:

> "Factual accuracy generally degrades with search depth while surface metrics remain stable" (SOURCED,
> [Cited but Not Verified: Parsing and Evaluating Source Attribution in LLM Deep Research Agents](https://arxiv.org/abs/2605.06635),
> Onweller et al. 2026, arXiv, §4.3) `single-source`
> against: "verifying LLM agent citations against retrieved documents tool call provenance" → no study varying reading
> depth per source; the closest evidence is this paper's own search-depth ablation

In the paper's ablation, accuracy fell as tool calls rose from 2 to 150, for two models: GPT-5.4 79 % to 17 %, Claude
Opus 4.6 80 % to 58 % (§4.3 Tables 2-3). The main benchmark covers 14 LLMs on 130 queries (§3.4), and Fact Check is an
LLM judge calibrated by human review (§5 Limitations). Queries per ablation cell are not stated in §3.4.
against: "verifying LLM agent citations against retrieved documents tool call provenance" → `dev lit search` returned
the provenance survey above and provenance-memory papers; none measures the effect of deeper reading per source, as
opposed to more sources, on citation accuracy.

The paper varies the number of searches, not the depth of reading per source, so it argues for fewer papers read
deeper, not against section reads (BELIEVED).

## 6. Recommendation (G1)

1. **Fix the parser first: code only, no new reading** (fixes 1a and 1b are one-line changes):
   - (a) Do not split a citation group at `;` when the following part is only a label (7 links).
   - (b) Feed `kind()` the claim's own segment text, not only the text before the parenthesis (14 claims; would
     have forced a read of r1's grep claim).
   - (c) Report an arXiv/DOI link in body text with no label in its segment as a problem on touched lines and a note
     elsewhere (80 links, 66 next to numbers).

   Together these raise the parsed claims from 135 toward about 215 (BELIEVED: 135 + 80, before de-duplication).
2. **Backfill with `--all`, then gate new notes on it.**
   - Today 4 of 135 claims pass every rule. The backfill reads about 98 sections and runs 131 contrary-evidence
     searches: about 280 k tokens, 1-5 runs.
   - It catches the superseded-version class by itself (VERIFIED for r1's case) and forces the read behind the
     wrong-N and over-generalisation classes (the latter only after 1b).
   - It cannot catch the wrong-conditional class.
3. **Version note (cheap).** Keep the version the arXiv API already returns, and note "cites vN, latest vM since
   <date>" for pinned links and receipts. 0 extra API calls. As in step 1, the code is small (BELIEVED).
4. **Receipts: build last, as a note, then decide.**
   - Build a `PostToolUse` hook on `Bash|WebFetch|mcp__arxiv__.*` that writes `<git-common-dir>/devkit/receipts/<branch>.jsonl`
     and stores the served text. cite-check then (i) checks quotes on papers `dev lit` cannot fetch against the
     receipt's text, which covers 21 of 58 received quotes today, and (ii) notes section claims without a section
     receipt.
   - Promote (ii) to a local FAIL only if, over the next 10 researcher runs, at most 1 in 10 refusals is a false one:
     a read that happened but that the per-branch log missed (ASSUMED threshold).
   - Expected friction is about 89 % of new claims refused at first check and about 11 k context tokens a run.
     Expected direct catches of r1's error classes: 0 of 4. The value is section context and checkability, not
     detection.
5. **Not for receipts.** The wrong-conditional (F11) class and the shallow-but-correct (F14) class need a reader who
   compares the claim's numbers and conditions with the quoted passage. That is G2's planted-error test and G3's
   extraction card.

## Open gaps

- The replay is per run. Cross-run reads (the lead's, round-mode scratch) are not credited, so the 0 of 18 and
  89 % figures are upper bounds on refusals under a per-branch log. Linking subagents to their branch from the
  transcripts (cwd) would measure this.
- Whether `max_chars` truncated any of the 29 MCP section reads is not in the results (unmeasured).
- The 80 % served-text floor and the 1-in-10 false-refusal threshold are ASSUMED.
- Only 1 of r1's 4 failing claims was written inside the transcript window, so the other three are judged from the
  merged text, not replayed.
- The never-received-quote comparison rests on 6 checkable quotes.
- Token figures convert characters at 4 a token (ASSUMED). Processed-token effects are an order-of-magnitude
  estimate.
- I filed no issues (round mode). Proposed for the synthesis:
  - a build issue for the parser fixes and the version note;
  - a research or build issue for the receipt hook as a note;
  - a backfill issue over the 19 notes.

## Sources fetched

- Read in full sections through `dev lit read`: arXiv 2605.06635 (§3.4, §4.1, §4.3, §5) and arXiv 2606.04990
  (§2.1 "Provenance origin and assurance", §7.6). Their metadata came through `dev lit get`.
- arXiv abs pages for 2605.17062 (version history, v3 and v4 abstracts) through WebFetch. Today's full text of
  2605.17062 came through `dev lit`'s fetcher.
- Claude Code [Hooks reference](https://code.claude.com/docs/en/hooks) through context7.
- Searches:
  - `dev lit search "verifying LLM agent citations against retrieved documents tool call provenance"`: OK, partial
    (s2 429).
  - `dev lit search "quotation accuracy citation errors scientific papers misquotation rate"`: OK.
  - `dev lit search "LLM cites passage it did not retrieve unsupported citation context attribution trace"`: OK.
- Repository code read: `devkit/citecheck.py` (`claims`, `_segment`, `Claim.kind`, `_judge`, `_placed`,
  `arxiv_titles`), `devkit/lit.py` (`full_text`, `read`), `devkit/fulltext.py` (`LOCATOR`, `locate`), `devkit/cli.py`
  (cite-check `--all`), `plugins/harness-ops/hooks/hooks.json`, `plugins/harness-ops/scripts/lint_after_edit.py`.
- `git log -S` on the four failing claims.
