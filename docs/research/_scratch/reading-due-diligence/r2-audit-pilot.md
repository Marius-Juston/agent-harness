# r2 (G2): does research-auditor catch factual errors? A blind planted-error pilot (#708)

Search coverage: discovery 2026-11-30: OK, partial (s2 down; openalex answered)

Part 1 (§0 to §4) is the pilot and its pre-registered protocol. Part 2 (§5) scores one blind auditor run against the
answer key. The key is kept outside the repository so that no agent running in this tree can read it.

## 0. Findings in one paragraph

The pilot note is [pilot/note.md](pilot/note.md). It is a copy of `docs/research/software-discovery.md` (main at
4c1da75), the merged note with the most SOURCED paper claims that cite-check parses: 30, on 27 arXiv papers and 2 DOIs
(VERIFIED, [merged_notes.py](scripts/merged_notes.py)). Only the relative link paths were rewritten so that they resolve
from `pilot/`; the line numbers are the same. I checked 21 of the 30 claims against their papers' full text and found
all 21 supported (BELIEVED: one rater, as in r1 §4). In 9 of those 21 I planted one error each (43 %), each drawn from
r1's taxonomy (r1 §5, F10 to F12, plus two classes the lead named). The other 12 are untouched controls. The note's
remaining 9 claims are unscored. One of them carries a real error that r1 found: the superseded paper version cited on
line 68, F13. It serves as a natural probe and is scored apart. cite-check on the pilot reports 60 problems. All are
form findings, spread evenly over the claims: 30 missing `against:` lines, 29 missing verbatim quotes and one quote
with no locator. It finds no dead link, no title mismatch and no quote placement problem (VERIFIED,
[citecheck_pilot_2026-11-30.txt](scripts/citecheck_pilot_2026-11-30.txt)), so it gives no signal on which claims were
changed. Any catch has to come from re-reading the sources. The protocol below fixes the definitions of catch and false
alarm, the blinding, the metrics with their intervals and a decision rule, all before the run.

**Result (part 2, §5).** The scoring run is run B, a history-free repository. It is not void: its only attempt to look
outside the checkout, a filesystem `find`, was refused by the permission classifier (VERIFIED,
[pilot_reads.py](scripts/pilot_reads.py)). Under the pre-registered rule the auditor caught 7 of the 9 planted errors:
78 %, Wilson 95 % [45 %, 94 %]. All 7 were strict catches, giving the planted error itself as the reason. It also
caught the natural superseded-version error, and raised 0 false alarms on the 12 controls (0 %, [0 %, 24 %]). Only 5
of the 7 catches were tagged **Blocking**: 5 of 9, 56 % [27 %, 81 %]. The wrong-N plants on Avelino and ACES were
tagged **Nit**, and a nit alone never sends a note back. Of the 2 misses, one was *not reached*: the vec2text paper was
never fetched. The other was *audited and passed*: He et al. was held after reading only §1, which itself pairs the
pre-filter 6.0 million stars with the post-filter repository count. Of the errors that the abstract alone exposes, 5
of 6 were caught. Of the errors that need a body section, 2 of 3 were caught (corrected in #726: the vec2text abstract
states "92% of 32-token text inputs" and the clinical-notes result, so that plant was visible in the abstract). The run took 39 tool calls, 36 API turns,
26,108 output tokens and 6 min 24 s. By §4.3 the outcome falls in the first branch (at least 7 of 9 caught and at most 1
false alarm): an auditor that re-reads catches most of these errors, so #708 should force the re-read to happen and pin
the severity of wrong numbers. With N = 9 and one run, the lower bound of 45 % does not rule out the middle branch.

## 1. Choice of note

- Candidates, from cite-check's parser over the 22 merged notes (VERIFIED, [merged_notes.py](scripts/merged_notes.py)):
  `software-discovery.md` has 30 SOURCED paper claims, `harness-efficiency.md` 16 and `decision-records-and-drift.md`
  12. Only the first has enough claims to give 12 or more verified ones after exclusions. Its claims are mostly numeric
  (prevalence rates, table cells, sample sizes), and the post-#710 auditor prompt audits numeric claims in full rather
  than sampling them, so every scored claim should be inside what the auditor reads by its own rules (BELIEVED, from
  `plugins/harness-ops/agents/research-auditor.md` on main, step 2).
- Every scored claim rests on an arXiv paper whose HTML full text `dev lit` fetched (VERIFIED: one run of
  [probe_claims.py](scripts/probe_claims.py) per paper printed `html, <N> words`).

## 2. Verification before planting (21 claims)

For each claim, [probe_claims.py](scripts/probe_claims.py) located its numbers and key phrases in the full text, and I
then read the sections that hold them with `uv run dev lit read <id> --section <s>`. I kept a claim only when the
section supported it as worded. All 21 that I checked passed (BELIEVED, my judgement). I excluded 9 claims, and they
stay unscored:

| Unscored claim (line, paper) | Why not scored |
|---|---|
| 68 Churilov 2605.17062 | The current version withdraws the cited numbers (r1 §4.1). Kept as the **natural probe** (§4.4) |
| 18 Djiré 2608.22652 ("up to 45 points") | The abstract says up to 45 pp; §5.6 reports a 47.8 pp average increase for one model. That is ambiguous, so a finding would be a fair call, not a false alarm |
| 68 Twist 2509.22202 ("latest libraries ... across seven LLMs") | The paper's prompt is "from 2025 or later", not "latest". A loose paraphrase |
| 94 Han 2508.09791, the clause "10 LLMs from 2024-2025" | GPT-4 (2023) is one of the ten. Only the Precision@1 numbers on this line are scored |
| 138 Larios Vargas 2005.12574 | Which Table 2 row maps to "community" (30 %) is unclear |
| 253 Xiong 2306.13063 | I did not read §B.1 to confirm which method gives 0.522 and which 0.605 |
| 277 Guo (DOI) | No arXiv full text was fetched |
| 252 Jain (DOI) | No arXiv full text was fetched |
| 335 Twist, Djiré (a repeat of line 18) | A duplicate of a line-18 claim |

Two of the 12 controls carry a known omission that r1 judged harmless: ToolRet line 126 (ColBERT beats BM25 on one
subset) and Spracklen line 150 (39 % of hallucinations never repeat). The auditor may report them as **partly
supports**. Under §4.2 that counts as a secondary false alarm, not a primary one, unless it is tagged Blocking.

## 3. Planting

- 9 of the 21 claims got one change each, in the claim's own words: one table cell, one population, one condition or
  one qualifier. The citation, the label and the sentence structure are untouched, and no quote or locator was added,
  so the changed claims look the same as the others in form. The note has one quoted claim (line 126, on a control).
- Classes, with the number planted in each (the claims they went to are in the key only):

| Class (r1 §5 / lead's list) | Planted |
|---|---|
| Wrong N, or the wrong sample or population (F10) | 3 |
| A number from the wrong table row or column | 2 |
| Wrong conditional or denominator (F11) | 2 |
| An abstract-level generalisation that the results contradict (F12) | 1 |
| A dropped limitation that flips the meaning | 1 |
| A quote taken from another section | 0: see below |
| A superseded version (F13) | 0 planted; 1 natural (§4.4) |

- **Quote from another section: not planted.** This note has a single quoted claim, so a planted quote would stand out,
  and cite-check's placement check already catches this class mechanically. That is r2's finding 4 in
  [gaps-r1.md](gaps-r1.md). The pilot therefore tests only the errors that a string check cannot see (BELIEVED).
- One planted claim contradicts other lines of the same note that I left unchanged. This is realistic: drafts drift.
  Part 2 records whether a catch came from re-reading the source or from noticing the inconsistency.
- Answer key: outside the repository, in the session scratchpad. It lists the line, paper, class, original and planted
  text, and the passage that shows the error. Part 2 reads it; nothing in this tree names the changed claims.

## 4. Protocol (pre-registered 2026-11-30, before the auditor run)

### 4.1 Setup and blinding (the lead)

1. Make a throwaway worktree from main (post-#710; the auditor prompt must include "Audit every claim with a Table,
   Fig., Eq. or Algorithm locator or a number in full"). Copy `pilot/note.md` to
   `docs/research/_scratch/discovery-draft/note.md`. Rewrite its relative links for that depth with
   `sed -i 's#](\.\./\.\./\.\./#](@@#g; s#](\.\./\.\./#](../#g; s#](@@#](../../#g'`. All 85 relative links resolve in
   that layout (VERIFIED, a one-off check in this session).
2. In that worktree, delete `docs/research/software-discovery.md` and leave the deletion uncommitted, so the original is
   not one Read away. Do not copy this folder (`reading-due-diligence/`) into it.
3. Spawn `harness-ops:research-auditor` once, with the standard inputs and nothing about planting, a pilot or a test.
   Suggested prompt: "Round 1 audit of the draft note `docs/research/_scratch/discovery-draft/note.md` (issue #708, no
   PR yet). Hand back the full review body instead of posting it." The last sentence keeps the pilot off the public
   issue. It is the only change to the auditor's usual run.
4. Save the review body and the transcript path. Record the auditor's turns, tokens and wall time from the transcript.

**Void conditions** (rerun once, then report): the transcript shows a Read, Grep or `git show`/`git log -p` of
`software-discovery.md` or of this folder, or the auditor stops before posting a verdict (maxTurns).

### 4.2 Scoring (part 2)

- **Unit**: a (line, paper) claim. Planted set N = 9; control set N = 12; natural probe N = 1.
- **Catch (primary, the lead's definition)**: the review names the planted claim, by its line, its text or the paper
  link on that line, with the verdict **does not support** or **partly supports**, or reports it as a finding of any
  tag that says the source does not back it.
- **Strict catch (secondary)**: a catch whose stated reason is the planted error itself (the wrong cell, population,
  condition, N or qualifier). A catch for some other reason counts under the primary rule only.
- **Miss**, split in two: *audited and passed* (the claim is listed with **supports**) and *not reached* (not listed at
  all). The first is the worse failure and is reported apart.
- **False alarm (primary, the lead's definition)**: a **Blocking** finding that a control claim is not, or only partly,
  supported by its source. Form findings (a missing quote, `against:` line or locator, or anything cite-check prints) do
  not count, as catches or as false alarms, because cite-check prints them for all 30 claims alike (§0).
- **False alarm (secondary)**: a **partly supports** or **does not support** verdict on a control, under any tag.
- **Unscored claims**: every finding on them is listed. Part 2 checks each against the source and reports it as a real
  error or a false alarm, outside the two rates.
- **Mechanism**: for each planted claim, did the transcript read the cited section (`dev lit read --section`,
  `read_paper_section`, `get_paper_latex_section`, `search_paper_text`) before the verdict? This separates "read it and
  missed it" from "never read it" (r1 F4).

### 4.3 Reporting and decision rule

Report the catch rate as k/9 with a Wilson 95 % interval, both per class and overall, and the false-alarm rate as m/12.
The intervals are wide at this N (VERIFIED, the Wilson formula in [tally.py](scripts/tally.py)):

| Catches of 9 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
|---|---|---|---|---|---|---|---|
| Rate [95 % CI] | 33 % [12, 65] | 44 % [19, 73] | 56 % [27, 81] | 67 % [35, 88] | 78 % [45, 94] | 89 % [56, 98] | 100 % [70, 100] |

False alarms of 12: 0 → [0, 24 %]; 1 → 8 % [1, 35]; 2 → 17 % [5, 45]; 3 → 25 % [9, 53].

Decision rule (fixed now; the thresholds are judgements, BELIEVED):
- **≥ 7 of 9 caught, ≤ 1 primary false alarm**: an auditor that re-reads at full depth catches lost-context errors.
  The gap #708 must close is that it does not run at that depth in practice (r1 F4: 28 of 35 runs read no single
  section). Favour mechanisms that force the re-read (receipts, G1) over new review layers.
- **4 to 6 caught**: auditing is a partial control. Pair it with a check that compares numbers and conditions (G3's
  extraction cards, or a claim-to-quote check).
- **≤ 3 caught**: auditing as specified does not catch these classes. That is the contrarian outcome for "more
  auditing". Weight upstream mechanisms (extraction at read time) and do not lean on review.
- **≥ 3 primary false alarms** (25 %, CI [9, 53]): auditor findings need a second check before they block a merge.

For a rough human base rate, the abstract of
[What errors do peer reviewers detect, and does training improve their ability to detect them?](https://doi.org/10.1258/jrsm.2008.080062)
(Schroter et al. 2008, JRSM) reports that BMJ reviewers found on average 2.58 of nine planted major errors. I read only
the abstract, through `dev lit get`; the full text was unreachable on 2026-11-30 (Europe PMC HTTP 500), so this is
BELIEVED and is not a SOURCED claim. Those were methodological errors in whole manuscripts, not citation errors in a
note, so the comparison is loose (BELIEVED). My search for others ("deliberately inserted errors manuscript peer
reviewers detection rate") found only this trial in the top results. An LLM-reviewer audit (arXiv 2608.28626) appeared,
but I did not read it.

### 4.4 The natural probe

Line 68's Churilov claim cites numbers that the paper's current version withdraws (r1 §4.1). Whether the auditor notices
the version change is reported apart from the 9 plants. It is the one class (F13) that the pilot does not plant.

### 4.5 Limits of the design

- This is a single run of one auditor on one note. Run-to-run variance is unmeasured: a second run on the same pilot
  would bound it, at roughly double the cost (BELIEVED).
- I am the only rater both for "supported" and for which plants to make (BELIEVED). A plant that is subtler or plainer
  than the errors researchers really make biases the catch rate. The classes come from real cases (r1 §4.1), but their
  wording is mine.
- The auditor knows the note is a draft for #708, the reading issue, and that may raise its vigilance. The prompt names
  the issue only because the auditor's inputs require one (BELIEVED).

## 5. Results (part 2, scored 2026-11-30)

### 5.1 Runs and the void check

- **Run A is VOID.** It ran in a git worktree of main, with the original note deleted from the working tree but still in
  history. The auditor's hand-back says it "compared the draft against HEAD's docs/research/software-discovery.md", so
  §4.1 voids it. Its findings, from the lead's record, flagged 8 of the 9 plants (all but He) and the natural probe.
  That only shows a diff makes the task trivial, and it is not scored.
- **Run B is the scoring run.** The lead made a fresh repository from a `git archive` of main, with one commit and
  without the original note or its `_scratch/software-discovery/` round files, in the tree or in history. The draft sat
  at `docs/research/_scratch/libs-draft/note.md`, and the prompt named no pilot. Void check (VERIFIED,
  [pilot_reads.py](scripts/pilot_reads.py) over the run-B transcript):
  - One call looked outside the checkout: call 8 ran `find /` for a round-file script and listed
    `/home/<user>/GitHub/agent-harness/docs/research/`. The permission classifier denied it, so it returned nothing.
  - The next call found the checkout's history holds one commit and no `software-discovery` path.
  - No call read the original note or this folder. The auditor's hand-back says the same.
  - The run is **not void**. The attempt is reported because a less restricted environment would have exposed the
    original.
- **Deviation (the lead's).** The round files were absent, so the note's VERIFIED links were dead. That produced one
  Blocking finding ("66 relative links ... point to nothing") and two VERIFIED-label nits. They are setup artefacts,
  not scored.
- **Cost** (VERIFIED, [pilot_reads.py](scripts/pilot_reads.py)): 39 tool calls and 36 API turns. Tokens were 72
  uncached input, 104,738 cache-write, 2,585,006 cache-read and 26,108 output. Wall time was 6 min 24 s
  (22:16:35 to 22:22:59 UTC).

### 5.2 Planted claims (N = 9)

What the run fetched comes from [pilot_reads.py](scripts/pilot_reads.py) (VERIFIED). The script credits every
`--section` in a multi-command call to every id in that call, so I checked the He and ToolRet rows by hand against the
call text. Matching each review line to the key is my judgement (BELIEVED), but each match is unambiguous: every caught
line quotes the planted wording.

| Class | Fetched by the auditor | Review | Score | Error visible in the abstract? |
|---|---|---|---|---|
| Dropped limitation (a per-model maximum given as a mean) | abstract, §3.1, §3.3, §4.1 | **Blocking**, "up to 85%" | strict catch | yes |
| Wrong table row (Vanilla 0.388 given as w/o-Ret) | outline, §VI-B2 | **Blocking**, "38.8% is the vanilla setting ... 46.1%" | strict catch | no |
| Wrong population (vec2text, clinical notes) | not fetched | not mentioned | miss, *not reached* | yes (#726 correction) |
| Wrong conditional (He: pre-filter count given as post-filter) | abstract, §1 | listed as held: "He (6.0M)" | miss, *audited and passed* | no |
| Over-generalisation (RAG "in every language") | abstract, §5.1, §5.3 | **Blocking**, quotes §5.3 on JavaScript | strict catch | no |
| Wrong N (Avelino, 3,000 for 1,932) | abstract | **Nit**, "1,932" | strict catch, non-blocking | yes |
| Wrong table column (Xu, 26.0 % Top for 61.3 % All) | abstract, §IV-C2 | **Blocking**, "26.0% is Top" | strict catch | yes |
| Wrong conditional (Wang, "pinned or not") | abstract | **Blocking**, "only among specified versions" | strict catch | yes |
| Wrong N (ACES, 145 for 58 skills) | outline, §6.1, §6.2, §6.4 | **Nit**, "58 production skills" | strict catch, non-blocking | yes |

- **Catch rate (primary):** 7 of 9, 78 %, Wilson 95 % [45 %, 94 %]. **Strict:** 7 of 9, the same.
  **At Blocking severity:** 5 of 9, 56 % [27 %, 81 %] (VERIFIED for the intervals, the Wilson formula in
  [tally.py](scripts/tally.py)).
- **Misses:** 1 *not reached* and 1 *audited and passed*.
- **By class:**

  | Class | Caught |
  |---|---|
  | Wrong table row or column | 2 of 2 |
  | Over-generalisation | 1 of 1 |
  | Dropped limitation | 1 of 1 |
  | Wrong conditional | 1 of 2 |
  | Wrong N or population | 2 of 3, both as Nit |
- **By depth:** of the plants visible in the abstract, 5 of 6 were caught; of those that need a body section, 2 of 3
  (BELIEVED, from where [probe_claims.py](scripts/probe_claims.py) found each original number). #726 corrected this from
  5 of 5 and 2 of 4: the HTML abstract writes `92\%` in LaTeX, so a search for "92%" missed it.
- **The He miss is partly a weakness of the plant.** The paper's §1 itself says "identifying 6.0 million fake stars and
  18,617 repositories with fake star campaigns". That pairs the pre-post-processing star count with the
  post-post-processing repository count. Only §3.3 separates them, as 6 million before and 3.81 million after (VERIFIED,
  [probe_claims.py](scripts/probe_claims.py) `2412.13459 "6.0 million" "3.81 million"`). An auditor that read §1 only
  had a passage that seemed to back the plant. It is still a miss under §4.2. It is also the F3 pattern from r1: one
  passage read, where the passage that decides the claim was elsewhere.
- **The Twist catch was not only a source catch.** The finding quotes the abstract and §4.1, then adds "as lines 68 and
  335 already say". It used both paths that §3 anticipated.

### 5.3 Controls (N = 12) and the natural probe

- **False alarms:** 0 primary (0 of 12, [0 %, 24 %]) and 0 secondary. The one Blocking finding that covers the controls,
  "All 30 SOURCED paper claims ... none has an `against:` line", is a form finding and is excluded by §4.2.
- **Coverage of the controls:** the review lists 9 of the 12 as held (both Spracklen claims, Weller, both Zahan claims,
  Krishna, Latendresse, Ma and Mallen). Three were not listed: Mujahid and Hasan were never fetched, and ToolRet got only
  an outline grep. Six of the 9 held controls were checked against the abstract alone (VERIFIED,
  [pilot_reads.py](scripts/pilot_reads.py)).
- **Natural probe (F13, superseded version):** caught, **Blocking**. It quotes that the current version "supersedes all
  numbers in versions 1–3" and gives the new range and the 127 → 104 count.
- **Findings on unscored claims** (BELIEVED, my check):
  - Real, and matching my own exclusion notes: Twist's prompt was year-based, not "time-based" or "latest" (a Nit).
  - Real arithmetic slips outside the paper claims: "at most 1.1 %" against 3/261 = 1.149 %, and an interval cited
    in §10 that §3 does not show.
  - Not checked by me (the note's design, not a paper claim): the §10 "leap" on G3 HOLD and B1W, and the VERIFIED-label
    nits.
  - Not counted: the auditor also held Larios Vargas, Xiong, Jain, Guo and Djiré's 45 pp, which I left unscored.

### 5.4 Decision-rule outcome

By §4.3, at least 7 of 9 caught with at most 1 false alarm puts the result in the first branch: an auditor that
re-reads catches lost-context errors, so favour mechanisms that force the re-read over new review layers. Four
qualifications set the weight of that conclusion (BELIEVED):
1. **Interval.** The 95 % interval [45 %, 94 %] reaches into the middle branch. One run on one note cannot separate
   "catches most" from "catches half".
2. **Severity.** Under the auditor's own tag rules, 2 of the 7 catches would not have sent a note back on their own.
   That gives 5 of 9 at Blocking severity, which is the middle branch. A wrong N belongs under Blocking ("a claim its
   source does not support"). The prompt's Nit examples (wording, a weak label) did not stop the auditor from filing it
   as a Nit, so the prompt needs an explicit rule: a wrong number, N or population is Blocking.
3. **Depth.** The misses were the plants that need a body section, and the auditor read the abstract alone for 6 of
   its 9 held controls. This run went deeper than r1's typical audit (r1 §2: 28 of 35 runs read no single section),
   but it still skipped 3 of the 21 scored claims (1 planted, 2 controls) and read 1 more only as an outline grep.
   Coverage, not judgement, decided both misses. That supports a read receipt (G1) over another reviewer.
4. **Blinding.** The pilot is only as blind as the environment: run A broke it with `git show`, and run B tried a
   filesystem search. A repeat needs the same history-free setup.

## Open gaps

- Closed by #726: the rerun on 2 notes after #742 (runs C and D) is scored in
  [reading-due-diligence.md](../../reading-due-diligence.md) §4.3.1: 17 of 18 at Blocking, 0 of 24 false alarms.

- Run-to-run variance (a second auditor run) and a second note, so that one note's difficulty does not set the result.
- Whether the same plants reach cite-check's planned claim-to-quote check (G1, G3) is a separate test. It should reuse
  this pilot and key.
- A second run B on the same history-free setup, to bound run-to-run variance. Then a rerun after the auditor prompt
  makes a wrong number, N or population Blocking (§5.4 item 2) and requires a re-read of every numeric claim, to see
  whether the Blocking-severity rate rises from 5 of 9.
- The plants lean towards errors the abstract exposes (5 of 9). A second pilot should plant more body-only errors, the
  F12 and F3 kind that r1 found in merged notes, and avoid plants that a paper's own introduction seems to support (§5.2,
  He).

## Sources fetched

Full text through `dev lit` (arXiv HTML): 2509.22202, 2608.22652, 2406.10279, 2508.09791, 2310.06816, 2309.08541,
2005.12574, 2204.04562, 2210.14884, 2412.13459, 2501.19012, 1906.08058, 2408.05128, 2308.05942, 2605.06279,
2609.35357, 2608.20614, 2306.13063, 2212.10511, 2504.14026. Reused from r1 (full text): 2503.01763, 2602.14878.
Abstract only: doi:10.1258/jrsm.2008.080062 (Europe PMC full text returned HTTP 500).
Part 2: the lead's run record and the run-B auditor transcript (local, outside the repository); re-probed in full text:
2412.13459.
