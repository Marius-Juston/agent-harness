# Changelog

Notable changes of each release (a `vX.Y.Z` tag), newest first. A project moves to a release with
`uvx copier update`; read the entries between its pinned tag and the new one first. v0.1.0 to v0.1.4 predate this
file: see [their GitHub releases](https://github.com/Marius-Juston/agent-harness/releases).

## v0.1.27 (2026-12-19)

A gate-parity fix release. In one project, `dev check` passed on 5 PRs that `dev integrate --local-ci` then sent
back for semgrep's bash rule `unquoted-variable-expansion-in-command`, each costing a worker round trip.

### Upgrading a project
Run `uvx copier update`, then `uv sync && uv run dev setup && uv run dev docs && uv run dev check`. These can need
attention:
- **`dev check` runs local-ci's semgrep step.** A new gate stage after zizmor reads the semgrep step from
  `[tool.devkit] local_ci` (rules commit, semgrep version, `--config` dirs, flags) and scans the files changed since
  the merge base, keeping `.semgrepignore` and semgrep's default ignores as local-ci does. It scans the whole tree
  when there is no base, the step or `.semgrepignore` changed, or more than 400 files changed. A pass is cached; an
  unchanged tree adds about 0.1 s, a scan of a few changed files 8-11 s. The rules tarball is fetched once per rules
  commit, so the first run needs the network and `uvx`; a failed fetch fails the stage, as local-ci would. Without
  a semgrep step in `local_ci` the stage does nothing, and under `CI` it is skipped. A committed script that
  local-ci flags now fails `dev check` with the same rule id. (#952, #953)
- **`spawn_guard.sh` refuses a blank hook payload before jq.** Under jq 1.6 a blank payload passed without its
  warning. (#953)

## v0.1.26 (2026-12-07)

An agent-effectiveness release. An audit of 30 days of transcripts and PRs across six projects found three gaps.
54 % of reviewed PRs were sent back in review round 1, mostly for checks only the reviewer ran. The
tester-after-feature-merge rule ran 0 times since it shipped. 11.8 % of builders hit merge conflicts with work
dispatched alongside them. Also a security bump of filelock to 4.3.0.

### Upgrading a project
Run `uvx copier update`, then `uv sync && uv run dev setup && uv run dev docs && uv run dev check`. These can need
attention:
- **Builders test edge inputs and run `dev mutants` before `dev pr`.** For each changed parser, matcher, URL or path
  rule or CLI argument, a builder tests malformed, empty, encoded, unicode and shell-special inputs, then runs
  `uv run dev mutants` in its worktree (no `--rev`). Each surviving mutant gets a killing test or a one-line reason
  under `Mutants:` in the PR body. This adds about 35-79 s per PR. It is kept or reverted after 30 reviewed PRs, by
  the pre-registered rule in `docs/research/test-suite-design.md` §11. (#939, #941)
- **A feature merge files a tester item.** `dev integrate`, `dev autopilot` and a train file a `type:test` P1 item
  `tester: #<pr>` after merging a PR titled `feat...` that changes non-test code. It owns only the test files that
  PR touched, so it holds no code away from builders. `dev autopilot` prints `test #<pr>: spawn harness-ops:tester`,
  and `dev agent-stats --reviews` ends with `feat merges with a tester run: k of n`. Opt out with `[tool.devkit]
  tester_after_feat = false`. (#940, #942, #944)
- **`dev board claim` refuses an item whose Owns overlap an item in progress or in review.** It names that item;
  `--overlap-ok` claims anyway. When two overlapping items are claimed in the same race window, the earlier claim
  wins and the later one is withdrawn. `dev board next` lists such items after the free ones, marked
  `waits overlap #N`. `dev board brief`'s hotspots now include the Owns of claimed items. Lockfiles, the generated
  docs directory and `.gitattributes` patterns marked `linguist-generated` or `merge=devkit-generated` never count
  as overlap. A script that matches the `board claim` usage line sees the new `[--overlap-ok]`. (#627, #943, #945)
- **`dev board wave` takes `-n N`** as well as a positional `N`, and the lead skill picks parallel work with it.
  (#627, #943)
- **filelock 4.3.0** fixes the 30 known filelock 4.2.1 advisories that made `uv audit` fail every CI run. (#938)

## v0.1.25 (2026-12-02)

A cite-check fix release. `archive.aps.org`, which serves American Physical Society meeting abstracts, answers every
script with HTTP 404, so a note citing one of its abstracts could never pass `cite-check --all`.

### Upgrading a project
Run `uvx copier update`, then `uv sync && uv run dev setup && uv run dev docs && uv run dev check`. These can need
attention:
- **`archive.aps.org` and `meetings.aps.org` are never fetched.** A link there is now the note `not checked: <host>
  forbids automated access or gives scripts no route`, not a problem, and a claim citing an abstract there can take
  the `abstract-only` tag. cite-check can no longer notice a wrong or dead link on these two hosts: open it in a
  browser. `journals.aps.org`, `link.aps.org` and `meetings-archive.aps.org` are fetched as before. (#934, #935)
- **A failure cached before its host was listed is checked again**, so a 404 already in `cite-cache.json` does not
  outlive the update by up to 14 days. This holds for every host on the list. (#934, #935)
- **The refusal for every listed host has the new wording above.** A script that matches `forbids automated access`
  still matches. (#935)

## v0.1.24 (2026-12-01)

A CI fix release. Since about 22:00 UTC on 2026-12-01 the arXiv API answers GitHub-hosted runners with HTTP 403, and
cite-check failed every CI run that touched a research note with "arXiv API unreachable".

### Upgrading a project
Run `uvx copier update`, then `uv sync && uv run dev setup && uv run dev docs && uv run dev check`. These can need
attention:
- **An arXiv API outage under CI is now a note, never a silent pass.** When the API cannot be reached, cite-check
  still checks each arXiv id against its cite cache (`cite-cache.json`), so a cached title mismatch or a missing
  version stays a problem. The note names every id it could not check, for example `arXiv API unreachable (arXiv
  API answered 403): 1 of 2 ids checked against the cite cache; unchecked: 2607.00002`. A fresh CI runner has no
  cite cache unless the workflow restores one, so expect every arXiv id in the changed notes to be listed there.
  Outside CI the outage is still a problem: run `uv run dev cite-check` locally, where arXiv answers, before a PR.
  (#929, #930)
- **CI counts as set only when `CI` is `true`, `1` or `yes`** (any case). `CI=false`, `0`, `no` or empty keeps
  cite-check strict; before, any non-empty value, including `false`, made it lenient. (#873, #930)

## v0.1.23 (2026-12-01)

A right-paper release. `dev lit read` and cite-check could read the wrong paper and check quotes against it. They now
refuse an open-access copy that does not print the record's title or DOI. From an arXiv e-print they refuse a main
.tex whose `\title` is not arXiv's title: 2108.04062's tarball held a different paper's draft. They refuse to contact
hosts whose terms forbid automated access, on a redirect too. cite-check now treats a direct PDF link (proceedings, an
author's copy, NSF PAR) as a paper's copy, and reads old-style arXiv ids (`math-ph/0609050`). An `Eq. N` locator is
confirmed against the PDF about half the time now, up from almost never.

### Upgrading a project
Run `uvx copier update`, then `uv sync && uv run dev setup && uv run dev docs && uv run dev check`. These can need
attention:
- **Re-check claims on the DOIs found to serve another paper's copy.** CORE files the repository records of papers
  that cite a work under that work's DOI, and `dev lit read` took the first one. A full text is now kept only when its
  title block prints the record's title as whole lines (case, accents, line breaks, hyphenation and markup folded),
  the title in other words, or its main title with an author's surname. A copy that prints the DOI in that block,
  or twice in its first 2,000 words, also counts. Any other copy is refused with `copy title mismatch: <host>`,
  and the next copy is tried (CORE is asked for 3 works, not 1). Copies found wrong so far:
  - `10.1137/1.9781611970777` (Boyd et al., the LMI book): a Kybernetika paper.
  - `10.1214/aoms/1177703550` (James 1964): a 1995 DML-CZ paper.
  - `10.1090/s0025-5718-1968-0226829-0` (Bareiss 1968): a Mathematics of Computation contents page.

  A note with a SOURCED claim on any of these should have its quote re-read (`uv run dev lit read <doi> --find
  '<quote>'`) and `uv run dev cite-check` re-run on it: the quote passed against the other text.
  (#908, #917)
- **The first reads after the update refetch, and may now refuse what they once served.** Each cached full text is
  checked once against its record's title on its next read. One that fails is fetched again. A PDF or CORE text
  cached without its title lines (one line per section) is re-read once. One whose record lookup does not answer is
  served unchecked until it does. A cached 'no copy' answer is asked again (oa.READER 4). Every cached arXiv e-print is
  refetched (eprint FORMAT 3). Each e-print also costs one arXiv API call for the paper's title, cached 7 days; an
  empty answer is asked once more live, then raises `arXiv title unavailable`, which is transient and never cached.
  So the first `dev lit read` and cite-check runs are slower. They can turn a quote that passed into a problem:
  - `copy title mismatch`: the copy is another paper's;
  - `source title mismatch: the main file X has \title '...', not arXiv's title '...'`: no .tex of the e-print
    prints arXiv's exact title (normalised; one differing word or number is a different paper). The source is
    refused, never guessed.

  Until a stale copy is re-read, `dev research search` can still list it (#915). (#908, #917; #916, #923)
- **cite-check refuses to fetch from hosts whose terms forbid automated access.** No devkit fetch contacts
  wiley.com, sciencedirect.com, sciencedirectassets.com, elsevier.com, els-cdn.com, ssrn.com, dl.acm.org,
  tandfonline.com or their subdomains, on the first URL or on any redirect hop. This holds for `dev lit read`,
  `--page`, an open-access copy and a link check alike ([tdm-compliance.md](docs/research/tdm-compliance.md)
  section 8.3). A link to one of these hosts is `not checked: <host> forbids automated access`, a note rather than
  a dead link. A docs-page quote on one is a note (the page could not be read). A SOURCED paper claim whose only copy
  is there has `no full text reachable`, a problem: cite the paper's DOI with an open copy, or a person reads it in a
  browser. (#857, #901, #903)
- **A SOURCED claim citing a direct PDF link alone is now a paper claim.** This covers a path ending `.pdf` or
  `par.nsf.gov/servlets/purl/<n>`, in a citation that names no arXiv or DOI link. The claim needs a verbatim quote, a
  locator and an `against:` line, and its quote is checked in that PDF (sections are approximate, as for any PDF).
  `dev lit read <url>` reads such a link as that one copy, `--find` included. A PDF beside a DOI in the same citation
  ("read in the [authors' PDF]") stays where the paper was read, not a second claim. A PDF that is no paper (a
  licence, a policy, a site's terms) takes the `not-a-paper` tag: its quotes are checked against the PDF's text as a
  docs page's are, with no locator or `against:` line. The tag is refused in a citation naming an arXiv id or a DOI.
  An untouched line gets notes only. Editing one, or `cite-check --all`, fails a PDF-link claim that lacks these,
  so tag licences and terms PDFs `not-a-paper`. (#857, #903)
- **An `Eq. N` claim is confirmed by the PDF far more often.** An equation is the paper's Eq. N when exactly one
  line on its page ends with the label `(N)`, and that line prints one of the equation's rows symbol by symbol in
  the source's order. No other source equation may fit the line. Over 30 cached e-prints with a PDF, 125 of 235
  Eq. locators were confirmed, up from 1, and none wrongly. A confirmed equation's quote is held to its LaTeX
  cells. The rest still get the 'check the PDF page' note. (#889, #909)
- **Old-style arXiv ids work everywhere.** `dev lit get/read/refs` (and `--source`, `--page`), cite-check, version
  pins and read receipts accept `archive[.SC]/YYMMNNN[vN]` (`math-ph/0609050v2`, `hep-th/9901001`).
  A subject class is dropped (`math.PR/0601001` is asked as `math/0601001`, the only form arXiv's API answers), so
  all spellings share a cache and receipt key. cite-check had cut `abs/math-ph/0609050v2` to `0609050`. A bare arXiv
  id beside an unlabelled link no longer counts as a number. (#850, #898)

### Added
- cite-check and `dev lit read` read a direct PDF link as a paper's copy, and the `not-a-paper` tag (above).
  (#857, #903)
- `devkit/arxivid.py`, one arXiv id grammar shared by lit, cite-check, eprint and receipts; `devkit/titlematch.py`,
  the exact title comparison for e-prints. (#850, #898; #916, #923)

### Fixed
- `dev lit read --source` read the longest .tex of an e-print. For 2108.04062 that was a draft of another paper
  ("Causal ImageNet..."), so source-checked quotes and numbers came from it. The main file is now chosen among files
  with `\begin{document}`, ranked by a 00README toplevel declaration, then `\documentclass`, then `\input` count,
  then a main/ms/paper name, then length; it must print arXiv's title. (#916, #923)
- `dev lit read` and cite-check served CORE's first work for a DOI, which could be a paper citing it. (#908, #917)
- The docs-page path of cite-check fetched any host, including those whose terms forbid automated access; a redirect
  from an allowed link onto one was followed. (#857, #901, #903)
- The read-receipt hook's budget test failed under load (50.1 ms against 50 ms). It is now a ratio to a calibration
  measured in the same test (`python3 -c pass`, 31 interleaved pairs): CPU under 3.7 times, wall under 8 times. A
  hook costing 3 times as much CPU still fails. (#907, #922)

### Changed
- `devkit/citecheck.py` was split below the 1,000-LOC ceiling: the quote-placement checks moved to
  `devkit/citeplace.py` (citecheck 997 to 820 LOC). (#885, #896)

### Research
- `harness-gap-survey.md` v1.2: §8 compares google-research/harness2 and six peer harnesses with this one from their
  code at pinned commits; §9 ranks what to adopt under a measured-evidence bar. harness2's one-step revision loop
  becomes an experiment on research notes (#878). (#837, #875)
- `agent-harness.md` §7's theorem-number entry states the equation rule and its measurement. (#889, #909)

## v0.1.22 (2026-12-01)

A settings-safety and reading-accuracy release. `copier update` no longer touches a project's
`.claude/settings.json`: `dev setup` merges in what a release needs, including any template security deny rule the
project lacks. A theorem's, table's or equation's number is the paper's only when its PDF prints it, and
`dev lit read --find` checks a quote with cite-check's own matcher. `dev eval` trials run without the caller's
GitHub and cloud credentials. `dev worktree remove` replaces `git worktree remove --force`. Section locators,
inline math and read receipts got accuracy fixes.

### Upgrading a project
Run `uvx copier update`, then `uv sync && uv run dev setup && uv run dev docs && uv run dev check`. These can need
attention:
- **Run `uv run dev setup` after every `copier update` from now on.** `.claude/settings.json` is now the project's
  after its first render (`_skip_if_exists`): `copier update` leaves it byte for byte, so it can no longer write a
  second `hooks` key (#816). Setup adds what a release needs there and prints each change, inserting only the new
  entries into the file's text: its indentation, compact arrays and `\u` escapes stay as they were. Today that is
  the plugin_check SessionStart entry, merged into the project's one `hooks` object; the harness marketplace ref,
  moved to the pin (so the harness-ops plugin follows to 0.1.22); and each template `permissions.deny` security rule
  the project lacks, appended after the project's own rules, none removed or moved. A project rendered before v0.1.3
  lacks `Read(~/.config/api-keys.env)`, for example. A deny rule the project removed on purpose goes in
  `[tool.devkit] settings_deny_skip`: setup never re-adds it and doctor does not flag it
  ([docs/SETUP.md](docs/SETUP.md#project-settings-after-an-update)). Setup adds or changes nothing else, so other
  template changes to that file (a new allow rule, say) no longer reach an existing project. `uv run dev doctor`
  names anything setup would add. A `hooks` or `permissions` that is not the shape Claude Code reads is refused by
  setup and named by doctor and the gate. (#816, #824; #829, #830, #833)
- **A project that updated to v0.1.21 with its own `hooks` should check `.claude/settings.json` now.** If copier
  wrote a second top-level `hooks` key, the gate's settings check and `dev doctor` fail it: keep one `hooks` object
  holding both the project's entries and plugin_check's (or delete the copy and let `dev setup` re-add plugin_check).
  (#816, #824)
- **`.claude/hooks/plugin_check.py` ships executable (mode 100755)**, as it did in v0.1.21. A project whose CI or
  pre-commit hook allowlists executable files must add it. (#820)
- **Theorem, table and equation numbers are now the PDF's.** `dev lit read <id> --section 'Theorem 1'` (also Thm,
  Lemma, Proposition, Corollary, Definition, Conjecture, Assumption, Remark) resolves a statement by the number the
  paper's PDF prints, and says which numbering it used: arXiv's HTML can number one differently (it printed Theorem
  4.1 for a paper's Theorem 1, and a thesis copied it). Without the PDF, or when the match is not unique, the HTML's
  number stands with a note to read `--page N` and cite the number printed there. cite-check notes a theorem
  locator whose number differs between the HTML and the paper, and holds a Table, Eq. or Algorithm quote to the
  LaTeX cells only when the PDF confirms the source's number; otherwise it falls back to the full-text check with a
  note. cite-check now downloads the PDF of each paper with such a claim (its text layer is cached beside it), so
  the first run after the update is slower and, where the PDF is unreachable (CI), prints such notes. An `Eq. N`
  claim is rarely confirmed and usually gets the note (#889). A thesis that cites theorem numbers from arXiv HTML
  should re-run `uv run dev cite-check` on its notes. (#851, #887)
- **Check a quote with `dev lit read <id> --find '<quote>'`, never grep.** It matches with cite-check's own
  normaliser (whitespace, line breaks, hyphenation, quote and dash styles, LaTeX escapes), prints the section and
  about 200 characters of context per quote, and exits 1 when any is missing. It works with `--section`, `--source`
  (a quote with ` | ` or ` & ` is matched against table, equation and algorithm cells) and `--page N`; repeat
  `--find` for several quotes. The researcher and research-auditor agents now use it. (#862, #882)
- **`dev eval` trials are isolated from the caller's credentials.** A trial runs under an allowlisted environment
  (locale, terminal, proxies, `ANTHROPIC_*`, `CLAUDE_CODE_*`) with an empty `HOME`, its own
  `CLAUDE_CONFIG_DIR` holding copies of the caller's settings.json, CLAUDE.md, rules, agents, skills, commands and
  plugins (only the login
  file `.credentials.json` is linked, so a token refresh reaches the caller; `.claude.json` is reduced to the
  account entry), no MCP servers (`--strict-mcp-config`), an empty `GH_CONFIG_DIR`, a fixed git identity, and no `GH_TOKEN`,
  `GITHUB_TOKEN`, AWS, Google, OpenAI, Hugging Face, npm, PyPI, Slack or Jira token or `SSH_AUTH_SOCK`. Its clone is
  `--no-local`, sharing no file with the grader's repository. A scenario that needed `gh` or a cloud login inside a
  trial no longer gets one; a Bedrock or Vertex user's trials no longer authenticate. A trial can still read or
  write the caller's files by absolute path (#860). (#840, #863)
- **Read receipts now log the forms agents write.** `cd <dir> && uv run dev lit read ... 2>&1 | head -60` (one
  optional `cd`, `2>&1` and `head`/`tail`/`sed -n`/`grep` filter) logs a receipt to the `cd` target's branch; any
  other compound line still logs nothing. (#836, #838)
- **cite-check under CI is lenient on a paper the runner cannot read.** When every copy answers 401, 403, 451 or 202,
  or serves under the minimum word count, a quote is a note naming each host, not a problem; outside CI it stays a
  problem. A 429 or 5xx on a link check, after its retry, is a note naming the source in every mode. (#867, #872;
  #817, #818, #823)
- **Cached HTML full texts are parsed again** on first read (format 3), so the first `dev lit read` or cite-check run
  after the update refetches them. (#849, #861)

### Added
- `dev worktree remove <path> [--dry-run]` removes a worktree whose only leftovers are ignored or untracked build
  files (`.venv`, `.scratch`, caches). It refuses the main worktree, the caller's, a locked or mid-rebase one, one
  another process works in, and one with a tracked change, an unignored untracked file or a commit no remote branch
  or merged PR holds. guard_bash's `--force` and `rm` refusals name it, and integrate removes a merged branch's
  worktree through it. (#876, #877)
- `dev lit read <id> --find '<quote>'` (above). (#862, #882)
- cite-check reads a quote cited to a `github.com/<o>/<r>/blob/<ref>/<path>` URL from the raw file. (#817, #823)
- The gate prints the end of each failed test's traceback first and keeps the full log's path within the lines it
  prints. (#753, #814)

### Fixed
- A project that kept its own `hooks` in `.claude/settings.json` and updated to v0.1.21 could get a second top-level
  `hooks` key, not a conflict. Claude Code keeps only one of them, so either the project's hooks or the plugin_check
  hook were dropped silently. The gate's settings check and `dev doctor` now fail a JSON file that repeats a key, and
  doctor names a file left with conflict markers instead of crashing on `.mcp.json`. (#816, #824)
- The gate's settings check raised AttributeError on a `hooks` that was not an object of matcher-group arrays (or on
  a plugin manifest whose `hooks` names hook files), and `dev setup` said ok on one. Both now name the place. Doctor
  no longer raises on a `.mcp.json` that is not an object. Setup, doctor and the gate also name, instead of raising
  on, a settings or MCP file that is not UTF-8, nests deeper than Python reads, or holds NaN or Infinity, and setup
  names a marketplace `source.ref` that is not a string. (#830, #833)
- `dev lit read --section X-A` returned IX-A: a numbered locator (3.2, A.1, IX, X-A, V-E2) now matches a heading's
  number exactly and a name matches from the start of a word ('References' gave '2 Preferences'). Plural locators
  ('Tables 2 and 4', 'Figs. 2-3') and `§V-E2` are read; an unnumbered heading in an old cache record belongs to the
  numbered section before it; '5 .5' no longer merges into one number. cite-check had dropped a claim's earlier
  quotes when a later quote held a parenthesis. (#800, #759, #743, #736, #780, #828)
- `dev lit read`'s HTML lost the prose inside an unclosed `<math>` until its parent closed; a `<math>` now drops only
  its MathML tokens. (#849, #861)
- Under CI, cite-check failed a quote whose full text the runner was refused (403) or got empty. (#867, #872)
- `[tool.devkit]` caps and slots accepted `'00'` and `'007'`; only canonical decimals are read now. (#871, #872)
- A property test of plugin_check failed in a fresh clone's cold Hypothesis cache; `missing()` is now pure and the
  test suite warms Hypothesis's Unicode tables first. (#753, #814)
- Wall-clock tests failed the gate when the machine's load average passed its core count; they time CPU now, with
  the same bounds. (#848, #870)

### Research
- `reading-due-diligence.md` §4.4.2 scores the per-paper extraction card pilot: it met the bar by its letter (17 of
  18 plants at Blocking) at 7.0x the cost, with both false alarms from card omissions, so cards are not adopted for
  recommendation-driving claims. (#728, #815)
- `agent-harness.md` §7 "Theorem numbers" records the PDF-confirmed numbering design. (#851, #887)

## v0.1.21 (2026-11-30)

A reading-fidelity release. `dev lit read` now reads a paper's tables, equations and algorithms from its arXiv LaTeX
source (`--source`) and renders a PDF page as an image (`--page`). cite-check sees every paper claim and checks every
quote in it. A table, equation or algorithm quote is checked against the LaTeX cells, an arXiv link pins a version,
and a docs or web quote is checked against the raw page. Per-paper extraction cards and a read-receipt log back
claims with evidence of reading. The researcher and research-auditor agents read the body section a numeric claim
rests on before writing or holding it. Two security fixes: `dev lit` and cite-check refuse loopback and private
addresses, and the secret scrubber catches tokens with a word character, escape or delimiter at their edges (known
gaps remain in both: #749, #798). Nineteen research notes had their SOURCED paper claims re-checked against the
full text.

### Upgrading a project
Run `uvx copier update`, then `uv sync && uv run dev setup && uv run dev docs && uv run dev check`. These can need
attention:
- **Run `uv run dev setup` once after the update.** It now runs the plugin install steps in the main checkout, not
  in the worktree it was started from. An install recorded only for a worktree loaded nothing once that worktree was
  removed. `dev doctor` counts an install recorded for any live worktree of the repository. (#705, #711, #715, #716)
- **A new SessionStart hook in the project's settings says when the harness-ops plugin is not loaded.** The update
  adds `.claude/hooks/plugin_check.py` and its `hooks.SessionStart` entry in `.claude/settings.json`. A session whose
  settings enable the plugin while it is installed only for another project used to start with no guards and no
  agents, silently; now it prints one line saying so. The template's ruff config ignores S603/S607 under
  `.claude/hooks/**`. A project that keeps its own `hooks` block in `.claude/settings.json` should merge the entry
  in by hand. Copier may write a second top-level `hooks` key instead of reporting a conflict (#816). (#705, #711,
  #714, #717)
- **Install poppler's `pdftoppm` to use `dev lit read <id> --page N`.** It renders page N of a paper's PDF to a PNG
  under `.scratch/` for an agent to Read: a figure, or a PDF-only paper's math. It is optional: `dev doctor` now
  prints a WARN line when it is missing (`apt install poppler-utils` / `brew install poppler`) and nothing else
  needs it. It runs under a time and memory limit, since the PDF is untrusted input. (#700, #771)
- **New `[tool.devkit] papers_dir` (`papers_dir = "docs/research/papers"` by default).** One TOML extraction card
  per paper lives there (`uv run dev research card`). The default is fixed: it does not follow `research_dir`, so set
  it if your notes live elsewhere. A card outside it is refused and its file name must be the paper's slug. A project
  with no cards needs no change. (#728, #789)
- **The read-receipt hook arrives with the plugin.** harness-ops adds a fail-open `PostToolUse` hook on
  `Bash|WebFetch|mcp__arxiv__.*`. It logs only paper reads (a Bash line that is exactly one `dev lit read <id>`, a
  WebFetch of an arXiv, doi.org or publisher `/doi/` URL, the arxiv MCP's read, search and abstract tools for a
  whole paper id) with the text they served, to
  `<git-common-dir>/devkit/receipts/<branch>.jsonl` (rotated at 16 MB, two generations kept). It prints nothing and
  adds about 18 ms a call. cite-check reads this branch's log outside CI and produces notes only: a quote on a
  paper `dev lit` cannot fetch is looked up in the text the reads served, and a section claim with no read of that
  section is named. (#729, #810)
- **cite-check reports more on lines a branch touches.** It now sees a claim whose label follows a `;`, a claim
  written after its link, and arXiv/DOI links with no label beside a number, and it checks every quote in a claim,
  not only the first. On a changed line each is a problem; on an untouched line it is a note, so an old note keeps
  passing until someone edits it. Expect the first edit to an old research note to surface work. (#725, #745, #781,
  #802)
- **arXiv citations should pin a version.** A SOURCED claim's arXiv link with no `vN` is a note naming the latest
  version to link, and a pinned version older than the latest is a note. A pinned version past the latest is a
  problem. Quotes are checked in the pinned version's text. (#701, #754)
- **`dev lit` and cite-check refuse non-public hosts, and fail closed.** A fetch to a host that is a loopback,
  private or link-local address, `localhost`, or a name resolving to any such address is refused. So is a host that
  resolves to no address: where names resolve only through a proxy, every `dev lit` and cite-check fetch is refused
  (lit treats it as transient and caches nothing; proxy support is #749). A note that cites a URL on localhost or a
  LAN host now gets that citation refused by `dev cite-check`, reported as status 0 with the reason. (#746, #751)
- **devkit adds `pylatexenc` (>=2.11)** for the e-print reader; `uv sync` installs it. (#699, #721)

### Added
- `dev lit read <id> --source [--section 'Table 2' | 'Eq. 1' | 'Algorithm 1' | <label>]` reads the arXiv e-print's
  LaTeX in memory, never extracted, under caps (200 MB unpacked, 10,000 members, 5 MB per .tex file, 20 MB of .tex
  in all). It drops comments, resolves `\input`/`\include`/`\import`, numbers floats by caption and equations by
  line, and expands the paper's own macros. cite-check checks a quote located at a Table, Eq. or Algorithm against
  that environment's cells: a number absent from the cells fails it. (#699, #721)
- `dev lit read <id> --page N` and a `read-from-plot` tag: a value read off a figure is never quote-checked, but a
  caption quote it carries is. (#700, #771)
- `dev research card` checks a per-paper extraction card (design, population, effects with intervals, limitations,
  not reported, conflicts) or prints its blind view for a second reader. A SOURCED claim may cite `card [e1, lim1]`
  linked to the paper's card instead of an inline quote; cite-check then checks the card's schema, each field's
  quote in the full text, and the claim's own words against the card. A changed card re-checks the notes citing
  it. (#728, #789)
- cite-check checks a SOURCED quote cited to a docs or web page against the page's raw HTML, not WebFetch's model
  extract. (#703, #734)
- `dev lit read` follows a landing page's `citation_pdf_url` / `citation_fulltext_html_url` one hop, prefers a
  Europe PMC JATS copy over a PDF, and finds a DOI by exact title for a record without one. (#706, #735)
- `dev lit read` names a 403 or 202 answer `refused by the site (HTTP <code>); a person may read it in their own
  browser`, never retries it, and reads figshare items through figshare's API (an embargo is reported as such). The
  researcher agent and the research skill never browse past a refusal; the gaps file lists each refused URL for the
  owner. (#707, #713, #712, #797)

### Changed
- Paper HTML keeps its numbers: LaTeXML math reads as its `alttext`, each table row is one line with ` | ` between
  cells (empty cells kept), and footnotes read `[footnote N: ...]`. Cached texts from the old parser are read
  again. (#698, #704)
- researcher: tables, equations, algorithms and numbers come from the LaTeX source (`get_paper_latex_section`) or,
  for a PDF-only paper, the rendered page. A numeric claim is drafted from quotes: the researcher first derives the
  open questions the claim depends on, quotes each answer, then writes the claim. (#698, #704, #727, #741, #700, #771)
- research-auditor: audits in full every claim with a Table, Fig., Eq. or Algorithm locator or a number, and
  samples the rest. A claim its source only partly supports through a wrong number, N, population, condition or
  version is Blocking. It holds a numeric claim only after reading the cited body section, writing its own answer
  first, and re-reads a read-from-plot claim on its rendered page. A planted-error rerun on two notes is scored in
  `reading-due-diligence.md` §4.3.1. (#702, #710, #714, #717, #726, #742, #757, #772, #808)
- guard_bash no longer refuses harmless compound commands: a Python heredoc that only edits files, or a heredoc or
  loop beside git. A script is checked as able to spawn unless it imports only a short safe list and holds no
  process call, exec, eval, getattr or dunder. (#690, #693)

### Fixed
- **Security:** `dev lit` fetched loopback, private and link-local addresses (cloud metadata included), because
  netsafe checked only a URL's scheme. It now refuses a literal non-public address, `localhost`, and a name any of
  whose resolved addresses is non-public, on every redirect and meta-tag hop. Open: the check resolves the name
  before the request, not the address urllib connects to, so a DNS-rebinding name can still pass; proxy-only DNS is
  refused rather than supported (#749). (#746, #751)
- **Security:** `scrubbed()` let a token through when a word character, an ANSI colour code, a JSON escape (`\n`,
  `\"`), `%3D` or `_` sat right before it, or when `, ) ] } & / > ? :` followed a gitleaks-ported token, and never
  cut a token split by an ANSI escape. Each rule now ends on its own token characters, and escapes are read three
  ways so a split token reads whole. Open: a token with both a stray escape start (`ESC[` or `ESC(`) right before
  it and an ANSI escape inside it is still missed (#798). (#778, #784, #788, #799)
- cite-check: a quote with `54%` failed against arXiv HTML whose math reads `54\%`; LaTeX escapes of plain
  characters now fold on both sides. (#763, #777)

### Research
- New note `docs/research/reading-due-diligence.md`: researchers read full text for 24 % of newly cited papers, and
  4 of 15 sampled merged claims were not fully supported; its ranked recommendations were filed as #725-#729.
  TICK/STICK read in full (§3.6). (#708, #737, #740, #764)
- `tdm-compliance.md`: no browser fallback for open-access copies that refuse scripts; ACM and Taylor & Francis
  terms read in a browser (Wiley's pages refused the browser, so Wiley stays unread) and 97 of 97 quotes
  spot-checked. (#707, #713, #600, #748)
- SOURCED paper claims re-checked with verbatim quotes in the full text in agent-harness.md,
  architecture-consolidation.md, architecture-grading.md, command-sequences.md, decision-records-and-drift.md,
  devkit-reuse-survey.md, docs-current.md, fix-now-vs-defer.md, gate-speed.md, harness-efficiency.md,
  harness-gap-survey.md, harness-metrics.md, issue-pr-automation.md, lit-search-quality.md, research-eval.md,
  semantic-code-search.md, software-discovery.md, test-floors-and-coverage.md and test-suite-design.md. (#556-#567,
  #597-#599, #732; #756, #758, #760, #761, #762, #765, #769, #770, #779, #783, #786, #787, #791, #793, #794, #803)

## v0.1.20 (2026-11-23)

A speed release. Session start (`dev orient`, run by the SessionStart hook) takes 6-8 s instead of 18-40 s. A lone
gate runs its tests on half the machine whatever `gate_slots` says. The gate no longer reads the board, and its
GitHub calls time out. On this repository's 32-core machine `dev check` went from 86-89 s to about 42-50 s. The
pre-commit hook no longer breaks when uv prunes its cache.

### Upgrading a project
Run `uvx copier update`, then `uv sync && uv run dev setup && uv run dev docs && uv run dev check`. These can need
attention:
- **Run `uv run dev setup` once after `uv sync`.** devkit now depends on `prek==0.5.3`. `dev setup` installs the
  pre-commit hook with `uv run prek install -f`, so the hook points at the project's `.venv/bin/prek`. A hook
  written by the old `uvx prek install` pointed into uv's cache, and after a cache prune every commit failed with
  `exec: prek: not found`. `-f` repairs such a hook. (#687, #688)
- **`dev check` no longer reports board conventions.** The "board conventions (warnings only)" stage spent 10-30 s
  of network reads holding the gate slot, and it could never fail a gate, so it left the gate. `uv run dev board
  lint` reports the same findings, and `dev orient` still shows their count. (#542, #686)
- **New `[tool.devkit] gh_timeout_s` (default 60).** A gate stage's `gh` call now gives up after this many seconds,
  and the stage reports the failure instead of holding the gate slot (a gh call with no timeout is the
  believed cause of one 918 s gate). Raise it only on a very slow link. (#542, #686)
- **pytest workers follow the gates running, not `gate_slots`.** A gate's workers were half the cores divided by
  `gate_slots`, so with 3 slots a lone gate got 2 workers on a 16-core machine. Now the divisor is the number of
  gates holding a slot when the test stage starts: a lone gate gets half the cores (at most 16, and at most one per
  2 GB free). The k-th gate to start gets half the cores divided by k. With up to 3 slots the gates together stay
  within the cores. On 16-32 cores with 4 to 8 slots, gates started one after another can use up to 1.35x the
  cores (more with more slots) until the earlier ones finish; this was accepted rather than adding a cross-gate
  ledger. (#683, #684)

### Changed
- `dev orient` reads the open and closed issue lists once each, and runs the board, the suite-audit trigger and the
  consolidation trigger concurrently. Sync reads manual blocks from the fetched comments instead of one `gh issue
  view` per blocked item. Measured: 22 s -> 6-8 s. `board next` 6.8 -> 2.7 s, `board lint` 9.9 -> 6.0 s, `board
  list` 6.7 -> 4.9 s. (#681, #682)
- The gate's selection fingerprint (`pytest --collect-only`) is collected while the other stages run, not after
  them. The pass record is byte-identical. (#542, #686)
- `gate.workers()` divides by the gates running (`gate.running_gates()`). Test stage here: 75-80 s -> 48 s.
  (#683, #684)

### Fixed
- The pre-commit hook pointed into uv's cache. (#687, #688)

## v0.1.19 (2026-11-20)

A fix release for v0.1.18's Bash guard. A project's own reviewer agent can post PR reviews and `Verdict:` lines
again, named by the owner in `DEVKIT_REVIEW_AGENTS`. Integrate and autopilot count a review only when it names the
required reviewer as a whole name. No session can write into a PATH directory outside the worktree, which
could shadow `gh` or `git`, and installing tools onto PATH is the lead's. The guards now fail closed on an internal
error. The architect, builder and lead agents work from `dev arch` and `required_reviews`, and
the template's ty stage skips research probe scripts.

### Upgrading a project
Run `uvx copier update`, then `uv sync && uv run dev setup && uv run dev docs && uv run dev check`. These can need
attention:
- **A project's own reviewer agent needs `DEVKIT_REVIEW_AGENTS`, exported by the owner.** v0.1.18's Bash guard let
  only harness-ops:reviewer and harness-ops:research-auditor post `gh pr review`, the review REST and GraphQL calls
  and `Verdict:` lines, so a project's own reviewer (a `security-reviewer`, say) was refused. Export
  `DEVKIT_REVIEW_AGENTS=security-reviewer` (comma-separated, bare or `plugin:name`) in the shell that starts Claude
  Code. A value set in a `.claude/settings*.json` `env` block is ignored on purpose, since an agent can write that
  file, and edit_guard refuses an agent edit that adds it there. The variable is per machine, not per project: it
  applies in every project started from that shell, and the guard matches the bare agent name, so a listed
  `security-reviewer` is allowed whichever plugin or project defines an agent of that name. Each listed agent still
  posts only as itself: a verdict naming another listed agent or a harness-ops reviewer is refused. The two
  harness-ops reviewers stay allowed without the variable. (#662, #665)
- **Skipping v0.1.18? Its first-gate risk applies to you.** v0.1.18 added the arch stage, which runs with or without
  an `[arch]` table (defaults: no import cycle, a 1,000-LOC module ceiling), and `[types] max_diagnostics = 0` in
  `.devkit/ratchets.toml` for the new ty stage. A project with an import cycle, a module over 1,000 LOC or any ty
  diagnostic fails its first gate after the update. Run `uv run dev arch` and `uv run dev check`, then in the update
  PR set `[arch] max_import_cycle`, pin each module over the ceiling under `[arch.module_loc]` and set `[types]
  max_diagnostics` to the counts they report (adopting the tables needs no `[[raise]]`). See v0.1.18's Upgrading
  section; a helper that writes these values is #659.
- **Integrate matches reviewer names as whole names.** `required_reviews` and `autopilot_trust_review` count a
  verdict review only when its body names the required agent exactly, not inside a longer name: a
  `security-reviewer` verdict no longer satisfies a rule requiring `reviewer`, which a plain substring match let it
  do. A review ending `Reviewed by <agent>.` with the configured name, as the harness-ops templates do, still
  counts. Requiring the closing line itself is #633. (#665, Refs #633)
- **The guards are defense-in-depth, not a sandbox.** guard_bash, edit_guard and file_guard read command text and
  file paths, so a command built at run time (or a tool they do not see) can get past them. They stop an agent's
  mistakes and the common bypasses; they do not contain a hostile agent. Keep the owner-only steps (merges through
  `dev integrate`, releases, approvals) with the owner, and do not rely on the guards to protect secrets on a shared
  machine. Research into Claude Code's sandboxed Bash as the enforcing layer is #674.
- **Writes into PATH directories are refused, for every session, the lead's included.** guard_bash and edit_guard
  refuse writing into a directory on the session's PATH that lies outside the worktree (`~/.local/bin`,
  `~/.cargo/bin`, ...), which could shadow `gh`, `git` or `uv` for the hooks and for the owner's own shells:
  redirects, `tee`, `cp`, `ln`, `install`, `rsync`, `mv`, `chmod`, `touch`, `mkdir`, `dd of=`, `sed -i`, curl,
  wget, tar and unzip outputs, and Python, perl, node or ruby code that writes. A recursive copy, a move or an
  extraction onto a directory that holds a PATH directory (`~/.local`, say) is refused as well. Run such a step
  yourself outside Claude Code. (#673, #678)
- **Installing tools onto PATH is the lead's.** A subagent's `uv tool install`, `uv python install`, pipx, `cargo
  install`, `go install`, `gem install`, brew, apt, dnf, yum, global npm, pnpm, bun or yarn installs, `make install`
  and `cmake --install` are refused; the lead session can still run them. A builder that needs a tool hands back
  and asks for it. An install into a staging directory inside the worktree (`make install DESTDIR=...`, `cargo
  install --root ...`) is refused too; #679 tracks allowing it. (#673, #678)
- **The guards fail closed.** guard_bash, edit_guard and file_guard used to let a command run when the guard itself
  raised; now any internal error exits 2 with "guard error, refused". A command that hits a guard bug is refused
  where it ran before: report the command, since the refusal is the bug. uv_add_guard stays fail-open. (#673, #678)
- **PATH counts only as the owner set it.** guard_bash reads PATH through owner_env, like the other owner
  overrides. A `.claude/settings*.json` `env` block that sets PATH, HOME or another settings locator puts the guard
  in a strict mode: every write outside the worktree, the temp directory and the project's auto-memory is refused,
  so a builder's write to the main checkout fails too. Remove such a setting rather than work around it. A bare `cd`
  now moves to home, as the shell does. (#673, #678)

### Added
- `hooklib/paths.py`, the guards' PATH-directory rules. (#673, #678)
- `DEVKIT_REVIEW_AGENTS`: the owner's extra agents allowed to post PR reviews and `Verdict:` lines, read only from
  the environment Claude Code started in. (#662, #665)

### Changed
- The architect starts from `uv run dev arch`; the builder splits a module near the arch LOC ceiling in its own
  issue and never raises the ceiling without the owner; the lead skill names `required_reviews` and the verdict
  format; the research-auditor's review ends `Reviewed by harness-ops:research-auditor.`; the harness skill measures
  research-skill changes with `dev eval research`. (#660, #663)
- The template's `[tool.ty.src] exclude` skips `docs/research/_scratch/`, as ruff's per-file ignore does, so a
  research probe script never fails a project's ty stage. (#661, #664)
- guard_bash and edit_guard refuse writes into PATH directories outside the worktree for every session and leave
  tool installers to the lead; the PATH rules moved to `plugins/harness-ops/scripts/hooklib/paths.py`. guard_bash
  also checks perl, node and ruby `-e` code for writes. (#673, #678)
- guard_bash, edit_guard and file_guard fail closed on an internal error. (#673, #678)

### Fixed
- v0.1.18's guard refused PR reviews and verdicts from every agent but the two harness-ops reviewers. (#662, #665)
- Integrate and autopilot attributed a review to an agent whose name appeared anywhere in its body, even inside a
  longer name. (#665)
- The local-first CI stand-in could fire up to 1 ms before `actions_start_s` (and the checks wait before
  `timeout_s`) when a jittered poll ended just short of the deadline; a pause landing that close is now stretched to
  it. (#666, #668)
- `test_integrate_wall_is_the_longer_of_gate_and_actions_not_their_sum` failed on a loaded CI runner; its bound now
  separates max from sum with room for scheduler noise. (#671, #672)

## v0.1.18 (2026-11-20)

The gate gains three stages: a ty type check held to a diagnostics ratchet, an architecture check (import contracts,
an import-cycle ratchet and a module LOC ceiling) and an advisory copy-of-existing-code warning. It prints each
stage's seconds and the 10 slowest tests. Integrate stands in for Actions on its own when a head shows within seconds
that Actions cannot run it (or always, with `ci = "local"`), and it gates the merged tree while Actions run instead of
after. The Bash guard refuses GitHub writes that bypass integrate or widen access, protects gh's credentials, and
bounds commands that can wait forever. New commands: `dev arch`, `dev autopilot`, `dev release`, `dev mutants`,
`dev code search`, `dev research search`, `dev lit snowball`, `dev lit read`, `dev gate-slots`, `dev eval research`,
and a project's own commands under `dev`. cite-check now checks claim quotes against the paper's full text.

### Upgrading a project
Run `uvx copier update`, then `uv sync && uv run dev setup && uv run dev docs && uv run dev check`. These can need
attention:
- **The arch stage runs in every project, with or without an `[arch]` table.** Its defaults are no import cycle
  (`max_import_cycle = 0`) and a 1,000-LOC module ceiling, so a project with an import cycle or a module over 1,000
  LOC fails its first gate after the upgrade. Run `uv run dev arch`, then in the update PR set `[arch]
  max_import_cycle` in `.devkit/ratchets.toml` to the cycle it reports and pin each module over the ceiling under
  `[arch.module_loc]` at its LOC. The table the update adds or changes needs no `[[raise]]`; once it is on main its
  values only go down, and raising one (or a new pin) needs an owner-approved `[[raise]]` with key `arch.<key>` or
  `arch.module_loc.<path>`. Import contracts are opt-in: `pyproject.toml` gets two commented-out
  `[[tool.devkit.arch.contracts]]` (no cycle among the package's modules; only the entry point imports the CLI).
  (#527, #529)
- **ty type check stage.** devkit now depends on `ty==0.0.107` (pinned exactly while ty is pre-1.0), so every
  project's gate runs `ty check` and counts its diagnostics. The update adds `[types] max_diagnostics = 0` to
  `.devkit/ratchets.toml`: a project with diagnostics fails until it fixes them or sets the budget to the count the
  gate reports (adopting the table needs no `[[raise]]`; delete `[types]` to have the stage only report the count).
  The budget only falls: raising it needs a `[[raise]]` on `types.max_diagnostics`, as will a later harness release
  that bumps ty. Diagnostics that depend on which packages are installed (`import-not-found` and two others) are
  shown but not counted. Exclude generated or frozen code under `[tool.ty.src] exclude`. (#59)
- **Local-first CI.** Integrate and the train now take the `--local-ci` stand-in path without the flag when a head
  shows Actions cannot run it: a job failed with GitHub's billing annotation, a job queued for a self-hosted runner
  none of which is online (after `actions_start_s`, 20 s, when the runner list settles it, else
  `actions_stranded_s`, 300 s), or no workflow run after `actions_start_s`. New `[tool.devkit] ci = "actions" |
  "local"` (default `"actions"`); `"local"` reads each head's checks once, refuses a required check Actions ran and
  failed, and stands in for the rest at once. A check Actions ran and failed still refuses in every mode. (#531, #554)
- **The `--local-ci` stand-in now runs the gate workflow's other steps.** The template's `[tool.devkit.local_ci]
  check` runs, after the gate, each `run:` step of `gate.yml`'s check job the gate does not cover: cite-check,
  gitleaks over history, `uv audit`, Semgrep and the SBOM export (about 25-40 s per stand-in). A project that kept
  its own `local_ci` table resolves the update's merge there; keep the list equal to `gate.yml`'s steps. (#544)
- **Semgrep CE in the gate workflow's security steps** (`uvx semgrep@1.186.0`, rules pinned to one semgrep-rules
  commit and downloaded per run) over shell scripts, workflow `run:` blocks and Dockerfiles. A finding fails CI;
  silence a false positive with `# nosemgrep: <rule-id>` and the reason beside it. (#50)
- **Guard changes refuse previously allowed actions.** For every session, the lead included: `gh pr merge` (CLI,
  REST or GraphQL), repo, gist, release, secret, variable and ruleset writes, non-GET `gh api` on settings,
  protection, rulesets, refs, collaborators, hooks and keys, ref deletes, commits made through the API, `gh repo
  fork|sync`, gh extension installs, `gh config set`, `gh alias set`, and `weakening-ok:` lines or devkit markers in
  gh, `dev board` or `dev pr` text. For subagents also: `gh issue close|edit|delete|transfer`, gh aliases and
  extensions, and non-GET curl, wget, python or node requests to `api.github.com`. PR reviews and `Verdict:` lines
  come only from the reviewer and research-auditor agents, each naming itself. gh's hosts file, `GH_TOKEN`,
  `GITHUB_TOKEN`, SSH private keys and whole-environment dumps (a bare `env` included) are refused to Bash, Read and
  Grep, and so is a Grep at or above `~/.config/gh` or `~/.ssh`. Merges go through `dev integrate`, releases through
  `dev release publish`, and owner approvals are posted by the owner. (#528, #601)
- **Guard overrides set in `.claude/settings*.json` `env` are ignored**, since that env reaches the hooks: set
  `DEVKIT_ALLOW_COPYLEFT` or `DEVKIT_LIT_RAW` in the launching shell instead. edit_guard refuses an agent edit that
  adds one to a settings file, and now also covers MultiEdit. (#191)
- **Commands that can wait forever are bounded.** guard_bash rewrites an until/while poll loop, `tail -f`, `watch`,
  `wait`, a long `sleep`, `gh run watch`, `gh pr checks --watch` and the like to `timeout <wait_bound_s> bash -c
  '...'`; exit 124 means the bound ran out. New `[tool.devkit] wait_bound_s` (default 3600, 0 turns it off). Inside
  the wrapper a `cd` does not carry to the next call. (#381)
- **New `[tool.devkit] background_nice`** (default 10, 0-19): `dev test` and the suite audit run pytest at that nice
  level, and the builder and researcher run heavy scripts under `nice -n <background_nice>`; gate stages keep the
  caller's priority. (#543)
- **New `[tool.devkit] commands`**: a project's own subcommands, `commands = { coverage = ["python", "-m",
  "study.coverage"] }` makes `dev coverage <args>` run that list in the project root. A name that is a built-in is a
  config error, so a later devkit adding that built-in asks you to rename yours. (#492)
- **Other new `[tool.devkit]` keys, all opt-in:** `autopilot_trust_review` (default "", a reviewer agent whose merge
  verdict on the current head lets `dev autopilot` integrate a harness PR) (#499); `release_files` (default
  `["pyproject.toml"]`, the files `dev release prepare` writes the version into) (#605); `contact_email` (default
  "", Unpaywall's contact address for `dev lit`; `UNPAYWALL_EMAIL` in the secrets file wins) (#9);
  `research_eval_dir` (default `evals/research`) (#590); `[tool.devkit.arch]` `contracts` and
  `type_checking_imports` (#527).
- **`required_reviews` can now be met by the reviewer.** Its posted review ends `Reviewed by harness-ops:reviewer.`,
  which the rule matches; before, following the template could never satisfy `required_reviews = { "<path>" =
  "harness-ops:reviewer" }`. This repository now requires that review on `devkit/` and `plugins/`. (#501)
- **cite-check is stricter on research notes.** Each SOURCED claim on a paper, on lines a branch adds or changes,
  needs a verbatim quote and a locator found in the paper's full text (numeric, method and limitation claims cannot
  rest on the abstract when the full text is reachable; no reachable full text needs `abstract-only`), and an
  `against: "<query>" → <result>` line recording one search for contrary evidence. Untouched claims report notes;
  `uv run dev cite-check --all` makes every claim strict. (#512, #592)
- **Research API keys.** `CORE_API_KEY` and `UNPAYWALL_EMAIL` join the two search keys in `~/.config/api-keys.env`
  (docs/SETUP.md); `dev doctor` reports all four and what each missing one costs. (#9, #622)
- **Output changes for scripts that parse them:** each gate stage line carries its seconds (`ok      1.5s ruff
  lint: ...`) and a slowest-tests list follows the tests stage; the gate's test-history record gains `stages`; `dev
  status --json` gains `gate_slots` and `gate_slots_source`; `board brief` quotes every section others can write
  inside a `<<<data <nonce>` envelope; a usage error prints the subcommand's usage and the nearest option. (#521,
  #523, #56, #524)
- **`devkit.board` is now a namespace over six modules** (`board_gh`, `board_issue`, `board_related`, `board_state`,
  `board_lint`, `board_brief`). `board.X` reads and monkeypatches still work; code that patches a part directly
  does not reach the others. (#625)
- **`dev mutants` needs the `agent-harness[mutants]` extra** (cosmic-ray), which rendered projects do not install
  yet: without it the command exits 2 with an install hint. (#134)

### Added
- Gate: a ty stage with a `[types] max_diagnostics` ratchet. (#59)
- Gate: an arch stage and `dev arch [--json] [--rev REV]`, a report of at most 8 lines (contracts, largest cycle, top
  3 hotspots, LOC ceiling). (#527, #529)
- Gate: an advisory warning when a change adds a type-1/2 copy of existing code (pyscn), never failing. (#123)
- Gate: each stage's wall time and the 10 slowest tests, also recorded in the test history. (#521)
- `dev gate-slots [n] [--clear]`: a machine-local gate-slot count that wins over `gate_slots`, owner-only. (#523)
- `dev autopilot [--dry-run]`: one deterministic lead iteration (sync, integrate green PRs, a wave to dispatch) in at
  most 15 lines; the lead skill runs it each loop tick. (#499)
- `dev release prepare|publish <version>`: bumps `release_files` and relocks after checking the CHANGELOG section,
  then tags, pushes and publishes the GitHub Release, rerun-safe. (#605)
- `dev mutants [--base REF] [--rev REV] [--all]`: advisory diff-scoped mutation testing; the reviewer runs it once
  per review. (#134)
- `dev code search "<words>"`: BM25-ranked functions as one-line cards; the builder's navigation line names it.
  (#545)
- `dev research search "<words>"`: BM25 over notes, their claims and cached full texts; the researcher's orient step
  starts with it. (#589)
- `dev lit read <id> [--section <loc>]`, the paper's full text by section, and cite-check's quote verification
  against it; the research-auditor checks quote, locator and two sources or `single-source`. (#512, #413)
- `dev lit snowball <ids>`: references and citations of accepted papers ranked by co-citation; the research skill's
  gap pass uses it. (#591, #618)
- Unpaywall, CORE and Europe PMC by DOI as open-access full-text locators. (#9)
- `against:` lines for decision-driving claims, checked by cite-check. (#592)
- `dev eval research`: a known-answer evaluation of the research skill (recall, claim support, tokens), with a
  held-out snowball arm. (#590, #619)
- `board feedback <pr> --dispose F<n>=fixed|filed|declined|false` and `agent-stats --findings`, the reviewer's
  false-finding rate. (#83)
- `[tool.devkit] commands`: project subcommands under `dev`. (#492)
- Semgrep CE in CI's and the template's security steps. (#50)
- `file_guard.py`: the Read and Grep guard for credential stores. (#601)

### Changed
- Integrate gates the merged tree while Actions run on it, killing the gate when a check fails. (#541)
- Integrate and the train admit a PR through one function, `devkit/integrate.py` `admit`; `--train` accepts
  `--override`, and the train reads branch protection and rulesets before admitting anything. (#473, #486)
- Integrate stands in for Actions automatically when they cannot run; `ci` and `actions_start_s` /
  `actions_stranded_s`. (#531, #554)
- The `--local-ci` check stand-in runs CI's check-job steps, here and in the template. (#544)
- guard_bash refuses GitHub writes that bypass integrate, credential reads and decoded code; its lexer, GitHub rules
  and wait bound moved to `plugins/harness-ops/scripts/hooklib/`. (#528, #601)
- guard_bash bounds commands that can wait forever. (#381)
- `board brief` wraps text others can write in an untrusted-data envelope. (#56)
- A wrong option prints the subcommand's usage and the nearest option. (#524)
- `dev test` and the suite audit run at `background_nice`. (#543)
- `devkit/board.py` split into six modules under the LOC ceiling. (#625)
- This repository requires a harness-ops:reviewer verdict on `devkit/` and `plugins/`, and the lead dispatches a
  tester after each feature merge. (#501)
- The consolidation trigger's dormant smell skips scripts named by CI, a command table or an active decision. (#634)
- `dev doctor` and `dev lit status` report all four research keys. (#622)
- This repository keeps `docs/HANDOFF.md` and `docs/questions/OPEN_QUESTIONS.md` as rendered projects do; the
  finished #174 re-measure script, `lit_bypass.py`, is deleted. (#650, #636)
- Research notes: researcher effort and a Sonnet search phase, text-and-data-mining terms, semantic code search,
  architecture grading, gate wall time, measuring the harness, a gap survey and docs that stay current. (#262, #587,
  #495, #496, #520, #502, #498, #497)

### Fixed
- The first `dev check` in a fresh worktree recorded a pass `dev pr` could never match when a stage wrote an ignored
  `.py` file; `dev pr` and the gate cache now share one pass lookup. (#485, #469)
- Integrate's gate ignored an owner's `weakening-ok:` line: the detached tree could not find the PR's issue. (#487,
  #251)
- The suite audit's reruns took one gate slot while other gates ran beside them under `gate_slots > 1`. (#475)
- gh calls failed on a transient network error (TLS timeout, reset, 502/503/504); reads now retry, and writes retry
  only after re-reading GitHub, so nothing is posted twice. (#538)
- The reviewer's review template did not name the reviewer, so `required_reviews` could never be met. (#501)
- `dev cite-check` crashed on a response body cut short. (#56)
- guard_bash refused a commit message containing `--no-veri` as a hooks bypass. (#605)
- An integrate wait could spin forever on a float remainder at its deadline. (#531)
- cite-check's claim line numbers shifted after a code fence. (#592)
- A failed subprocess in the post-merge conflict check crashed a train that had already landed. (#499)
- `dev lit snowball`'s coupling call varied with the hash seed and missed the cache. (#591)
- A cite-check title mismatch in `docs/research/agent-harness.md` §12d. (#616)

## v0.1.17 (2026-11-01)

Several gates can run on one machine at once (`gate_slots`), integrate can land several ready PRs behind one gate
(`dev integrate --train`), and a gate run in one worktree can no longer report another worktree's results or reuse
a pass recorded for a different test selection. `devkit/workflow.py` is split into focused modules, ending the
import cycle around `devkit.checks`.

### Upgrading a project
Run `uvx copier update`, then `uv sync && uv run dev setup && uv run dev docs && uv run dev check`. These can need
attention:
- **New opt-in `[tool.devkit] gate_slots`** (default 1, so nothing changes until a project sets it): the number of
  gates that may run at once on one machine, each holding one of the lock files `gate.lock`, `gate.lock.1`, ... in
  `<git-common-dir>/devkit/`. Integrate's gate still takes the next free slot ahead of queued worker gates, and the
  test workers are divided among the slots. A gate also honours slot files left by a larger setting, so **lowering
  `gate_slots` takes effect only once the extra `gate.lock.<n>` files are deleted while no gate runs** (`dev status`
  lists every holder). A value below 1, or a bool, string or float, is a config error. (#461)
- **The gate's first line names the worktree, the interpreter and the devkit directory it runs**, and a
  `gate: WARNING: ...` line follows when devkit or python comes from another worktree of the same repository (a
  sibling's venv or editable install). Fix that setup rather than ignoring the warning: such a gate runs the
  sibling's code. A venv outside the project or an editable harness checkout elsewhere is only named. (#463)
- **Cached passes now re-check the collected test selection.** A pass record stores a fingerprint of the node ids
  `pytest --collect-only` lists, and a cache hit is reused only when it matches, so a pass scoped on a feature
  branch is not reused on main at the same tree. Records written before this release carry no fingerprint and are
  never reused: every tree re-gates once after the upgrade, and each cache check costs one collect-only run. (#462)
- **`dev integrate --train N <pr>...`** is new: it gates up to N ready PRs merged together once, lands each as its
  own squash commit with one push of main, and on failure bisects to the first breaking member and sends back only
  that one. A protected main that refuses a direct push stops the train with nothing landed (#472). (#464)
- **`--harness-ok` now takes PR numbers.** In a train it clears only the members named and refuses a number that is
  not a member (and duplicate members); on a single integrate, a bare `--harness-ok` still clears that PR, and a
  number other than that PR is refused. Scripts that pass it with a value must pass PR numbers. (#464)
- **devkit internals moved out of `devkit.workflow`.** A project or script importing devkit internals from
  `devkit.workflow` should import them from the new modules: `devkit.quota` (quota cap and usage polling),
  `devkit.branches` (worktree listing, branch pruning), `devkit.prtext` (Reuse:, title and session-leak rules),
  `devkit.ci_status` (PR check polling, `--local-ci`), `devkit.merging` (merge with main, conflicts, stacked
  retargets, `regenerate`) and `devkit.fixloop` (fix loop, send-backs, scrubbing, outcome records, `--why`).
  `devkit.workflow` keeps re-exporting what the plugin scripts import (`_gate_passed`, `REUSE_FORMS`,
  `reuse_problem`) and what `devkit.train` reads through it, so a plugin older or newer than the project's devkit
  keeps working; anything else, `SESSION_URL` for one, is no longer there. Tests that monkeypatch `workflow.git` or
  `workflow.state_dir` to steer moved code must patch the new module too. (#442, #443, #444, #445, #446, #448)
- **`dev agent-stats` scorecard counts as `--cost`/`--reviews`/`--misses` do:** it drops runs with no real
  assistant message and skips `<synthetic>` messages, so the main-session row can show fewer runs and higher
  medians than before on the same transcripts. Compare scorecards across the upgrade with that in mind. (#450)

### Added
- `[tool.devkit] gate_slots`: N concurrent gate slots per machine, merges still first; `dev status` lists every
  slot holder. (#461)
- `dev integrate --train N <pr>...`: a merge train that gates several ready PRs together and bisects on failure; the
  multi-agent spec gains it as step 9. (#464)
- The gate's first line names its worktree, interpreter and devkit, with a warning for one from another worktree.
  (#463)
- `devkit/quota.py`, `devkit/branches.py`, `devkit/prtext.py`, `devkit/ci_status.py`, `devkit/merging.py` and
  `devkit/fixloop.py`, holding code moved verbatim out of `devkit/workflow.py` (1,279 -> 934 lines in the last
  step). (#442, #443, #444, #445, #446, #448)
- `devkit/diffparse.py`, a leaf module holding the diff parser moved from `devkit/weaken.py`. (#449)

### Changed
- `--harness-ok` takes PR numbers; a bare `--harness-ok` clears a single integrate only. (#464)
- A pass record stores the collected test selection's fingerprint, and a cache hit needs it to match. (#462)
- `devkit.checks` no longer imports `devkit.cli` or `devkit.weaken`: `gate.check` takes a parser factory, and the
  largest import cycle goes from 7 modules to none. (#449)
- `dev agent-stats` has one transcript reader for the scorecard and `--cost`/`--reviews`/`--misses`; the scorecard
  skips synthetic turns and runs without a real one. (#450)
- This repository's consolidation trigger excludes research scratch, eval fixtures, `tests/fixtures` and `template`
  (its own `[tool.devkit.consolidation]`), and decision D24 freezes `scripts/suite_metrics.py` as evidence. (#451)

### Fixed
- A queued `dev check` could report another worktree's test output as its own: two gates failing in the same second
  shared one log file, and concurrent writers of `test-history.jsonl` crashed or lost runs. Logs now have unique
  names and the history is written under a lock. (#463)
- A pass scoped on a feature branch was reused by `dev check` on main at the same tree. (#462)
- A gate passing through the wait queue to a free slot printed the waiting notice. (#461)
- A test of integrate wrote `pr-7.outcome.json` into the clone's real shared state dir on every run. (#448)

## v0.1.16 (2026-11-01)

Integrate needs the lead less: it regenerates declared hash lines and copied action pins when a PR's head is merged
with a moved main, refuses a PR whose body no longer links its branch's issue or that lacks a required review, and
`dev handoff` and `dev status --resume` rebuild the state a lead needs after a restart from the board and the
worktrees.

### Upgrading a project
Run `uvx copier update`, then `uv sync && uv run dev setup && uv run dev docs && uv run dev check`. These can need
attention:
- **PR bodies must link the branch's issue.** `uv run dev integrate` refuses a PR on an `<n>-slug` branch whose body
  has neither `Closes #n` (or another closing keyword) nor `Refs #n`, before the gate and whatever `--override`
  says, and sends it back through the fix loop. `dev pr` writes the line, so only PRs opened or edited by hand need
  it (`gh pr edit <n> --body ...`). Branches without an `<n>-` prefix (Dependabot, release-please) are never
  refused. (#434)
- **New opt-in `[tool.devkit]` keys**, all off by default, so nothing changes until a project sets them:
  - `regenerate`: a list of argv lists integrate runs after `dev docs` in the merged tree, so a PR whose only
    conflict with main is a generated line (a hash ledger, say) merges without a send-back. Mark each such file
    `merge=devkit-generated` in `.gitattributes`; a failing command stops integrate before the gate. The template's
    `pyproject.toml` has a commented example. (#386)
  - `required_reviews`: changed-path glob or prefix -> reviewer agent name. Integrate refuses a PR touching such a
    path until a trusted verdict review naming that reviewer says `merge` on the head or an ancestor of it;
    `--override` does not lift it. (#391)
  - `action_pins`: source workflow -> globs of its copies. `dev docs` moves a copy's action commit pins to the
    source's, and the gate's generated-docs stage fails when a copy lags. (#431)
- **Raised ratchet floors apply to this repository only** (`min_tests` 2246, `min_coverage` 91 in its own
  `.devkit/ratchets.toml`); a project's floors are its own. (#439)

### Added
- `[tool.devkit] regenerate`: integrate runs the declared commands after `dev docs` in the merged tree and commits
  what they change. (#386)
- `[tool.devkit] required_reviews` and integrate's required-review refusal. (#391)
- `[tool.devkit] action_pins` and pin syncing in `dev docs`; this repository syncs the template's workflows to
  `ci.yml`, and its CI runs `dev docs` before the gate on Dependabot PRs. (#431)
- `uv run dev handoff` rebuilds the handoff file's In flight, Just merged and Next sections from the board and the
  default branch's log, keeping every hand-written section byte for byte; integrate refreshes it after a merge unless
  the checkout is on the default branch. A missing handoff file is a no-op. (#394)
- `uv run dev status --resume` lists every agent worktree with commits ahead of main or uncommitted edits, with its
  issue, branch, open PR, last commit, first unresolved review thread and a one-line resume prompt (`--json`
  too). (#388)

### Changed
- `dev integrate` refuses a PR body without `Closes`/`Refs` for its branch's issue, and checks the body again after
  the gate. (#434)
- The lead skill resumes from `dev status --resume` (section 5) and names `dev handoff` (section 6). (#388, #394)
- This repository's ratchet floors: `min_tests` 1021 -> 2246, `min_coverage` 81 -> 91. (#439)

### Fixed
- A PR whose `<n>-slug` branch claims an issue could merge after its body lost the `Closes` line, leaving the issue
  open. (#434)
- Dependabot bumps of `ci.yml` left the template's `gate.yml` and `board.yml` on an older `astral-sh/setup-uv` pin;
  both now match `ci.yml` (10.3.3). (#431)
- The copier-update conflict test failed on every branch past v0.1.15, which no longer stores `harness_ref`. (#388)

## v0.1.15 (2026-11-01)

The lead relays less: `copier update` moves the pins on its own, integrate sends a failing PR straight back to its
worker, PR titles follow Conventional Commits, and durable rules get a decision table the gate watches. Four
hand-rolled matchers were replaced or hardened from the #416 reuse survey
([devkit-reuse-survey.md](docs/research/devkit-reuse-survey.md)).

### Upgrading a project
Run `uvx copier update` (a plain update now moves the devkit and plugin pins: `--data harness_ref=<tag>` is no
longer needed, and this update moves them even when `.copier-answers.yml` still holds an older stored answer), then
`uv sync && uv run dev setup && uv run dev docs && uv run dev check`. `uv run dev doctor` warns when a project's
pins lag its template (an update made with a plain `copier update` before this fix) and names the
`--data harness_ref=<tag>` command that repairs it. (#163) These can need attention:
- **Run `uv run dev docs` after the update.** It writes the new `docs/generated/decisions.md`, which the gate's
  generated-docs stage needs and the template's HARNESS.md links. `.devkit/decisions.toml` is project-owned: copier
  creates it once and never updates it, and the gate's new "decision table" stage warns when an active row's
  `enforced-by` literal leaves its path. (#226)
- **Retitle open PRs.** `uv run dev integrate` refuses a PR whose title is not Conventional Commits
  (`type(scope): outcome`, lowercase type, ` (#n)` optional), before the gate and whatever `--override` says. `dev pr`
  writes such titles from the issue, so only PRs opened by hand or before the update need it
  (`gh pr edit <n> --title ...`). The template's `dependabot.yml` gives Dependabot PRs `build(deps):` / `ci(deps):`
  titles. A project whose main does not use Conventional Commits opts out with `conventional_titles = false` under
  `[tool.devkit]`. (#100)
- **Raised dependency floors.** The devkit now requires `pytest>=9.2.0`, `hypothesis>=6.170.13`, `ruff>=0.17.3`,
  `zizmor>=1.31.1` and `diff-cover>=11.0.0` (and the template's dev group `copier>=9.19.1`). A project that pins
  any of them lower must raise its pin, or `uv sync` cannot resolve. pytest 9.2 makes `-c` with a missing path a
  usage error and the `indirect`, `ids` and `scope` arguments of `parametrize` keyword-only. (#426)
- **`pathspec` is a new runtime dependency** of the devkit (`pathspec>=1.1`, MPL-2.0, used unmodified), for rule
  `paths:` matching. (#421)
- **The subagent cap moved to `settings.local.json` (under `.claude/`).** The checked-in `settings.json` no longer
  pins `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS` (12), because a checked-in `env` beats the owner's shell. The template
  renders the git-ignored `settings.local.json` once with a default of 24 and `copier update` never touches it again;
  change the cap there, per machine. An owner's own value in either file is kept. (#393, #401)
- **New gate stages.** "package installs in code and scripts" fails an added line of code or script that runs a
  package install (pip, apt, npm, conda, `curl | sh` and others), also through a subprocess or a `" ".join([...])`;
  list a file that legitimately does so in `.devkit/install-allow.txt` with its reason (`[tool.devkit]
  install_allowlist`). (#392, #423) "rules provenance and paths" checks rules-file bullets for provenance and real
  paths. (#78) Backticked `dev` command spans in docs with a bad flag or a leftover positional are warnings for now.
  (#229)

### Added
- `.devkit/decisions.toml`, a `decision table` gate stage and the generated `docs/generated/decisions.md`: durable
  prose-only rules with `enforced-by` markers the gate checks. (#226)
- `uv run dev gotcha <path> <lesson>` and `/harness-ops:gotcha`: a one-line lesson goes into the path-scoped Claude
  Code rules file with its issue and date, checked by the gate's rules stage. (#78)
- Integrate closes the fix loop: a conflict, failed gate or fixable refusal posts one PR comment with the reasons,
  the last 40 failing lines and the open feedback, moves the item back to in-progress with its claim kept, and names
  the worker to resume; `board brief` shows it as "Fix before merge". The 3rd failed cycle blocks it `needs owner`.
  Tokens and session links are cut from the comment. (#110)
- `dev pr` writes a Conventional Commits title from the issue, `dev pr-title` checks one, and integrate refuses a
  non-conforming title. (#100)
- The gate's package-install stage and `.devkit/install-allow.txt`; builder, tester and researcher must never wrap a
  denied or guarded command in a script, subprocess or alias. (#392)
- `dev doctor` checks the binaries configured MCP servers need (e.g. ripgrep for lean-lsp-mcp). (#390)
- The research note on libraries to replace hand-rolled matchers and parsers in devkit. (#416)

### Changed
- `harness_ref` is never asked: it is always the template's own release, and an update drops the stored
  answer. (#163)
- Rule `paths:` globs are matched as Claude Code matches them (node-ignore semantics, brace expansion, comma
  splitting) with pathspec's `GitIgnoreSpec`; patterns that do not compile are dropped with a warning. (#421)
- The install check matches whole Python statements (stdlib `ast` with folded string constants) and joined shell
  continuations, not single lines. (#423)
- `scrubbed()` also redacts gitleaks' vendor-prefix credentials (Slack, GCP, PyPI, npm, GitLab, Hugging Face,
  Stripe, private keys, JWTs, URL passwords); `Bearer` needs 20 or more characters, so "Bearer of news" stays. (#422)
- `check_dev_commands` parses each `uv run dev` span with devkit's own parser, so its options cannot drift from
  the CLI. (#229)
- The research skill defaults to 3 researchers and 2 rounds (5 and 3 under 'wide'), with one extra round only when
  the last changed the recommendation; researchers quote and locate each claim and tag single-source ones. (#84)
- A gate waiting for the machine lock behind a worker's check no longer uses up integrate's deadline: the deadline
  starts once the lock is held, the wait is bounded by `gate_lock_wait_s` (7200), and integrate's gate goes
  first. (#385)
- `dev pr` with several `Closes #N` moves every closed issue claimed on the branch to status:review. (#384)
- One `dev integrate --local-ci` merge was verified end to end with Actions not running. (#108)
- Dependency bumps: filelock 4.2.1, the python group (#426), `astral-sh/setup-uv` 10.3.3 and
  `actions/upload-artifact` 7.0.2 (also in the template's `gate.yml`). (#383, #424, #425)

### Fixed
- `copier update` reused the `harness_ref` answer stored in `.copier-answers.yml` over the new release's default, so
  template files moved while the dev-group, uv-source and plugin pins stayed on the old tag. (#163)
- `board new` printed ` (ready)` and exited 0 when label creation or `gh issue create` failed or returned no issue
  URL; it now exits non-zero with the cause. (#387)
- The template pinned the subagent cap in the checked-in `settings.json`, overriding the owner's shell. (#393)
- The gate lock-wait integrate test raced a timer under `dev test --affected` load; it now synchronises on
  events. (#407)
- The copier-update subagent-cap test assumed the previous release pinned the cap, and would fail once a release
  without the pin shipped. (#402)

## v0.1.14 (2026-10-21)

The harness runs in the environment the project declares, not the one the machine happens to have: plugin hooks work
on an older system `python3`, a sourced ROS (or any shell `PYTHONPATH`) no longer breaks the gate's tests, and the
owner's git config no longer changes the git output devkit parses.

### Upgrading a project
Run `uvx copier update --data harness_ref=v0.1.14`, then `uv sync && uv run dev setup && uv run dev check`. These can
need attention:
- **The gate, `dev test` and `dev suite-audit` ignore `PYTHONPATH`, `PYTHONHOME`, `PYTHONOPTIMIZE`,
  `PYTHONWARNINGS`, `PYTEST_PLUGINS` and `PYTEST_ADDOPTS`** from the shell, as CI never sets them, and print which
  ones they dropped. If the tests relied on one of them, move it into pytest's `pythonpath` or `filterwarnings`
  option in `pyproject.toml`. `dev doctor` warns while one is set, because ad-hoc `uv run python` still sees it.
  docs/SETUP.md has a new *Host Python environment* section. (#372, #376)
- **Every `dev` command pins git's default output** for the git it starts, through `GIT_CONFIG_COUNT` entries
  (`color.*=never`, the `a/` `b/` diff prefixes, non-relative and quoted paths, no signatures in `git log`), and
  `git diff`/`log`/`show` run with `--no-ext-diff`. The pins reach every subprocess of `dev`, the project's test suite
  under `dev test` included. (#374)
- **Plugin hooks need `python3` 3.10 or later** on the machine. `dev doctor` checks it. (#370)
- **Test-only optional extras belong in the dev group.** `uv sync` and CI's `uv sync --locked` install no extras and
  remove any installed by hand. This is a project-side fix; docs/SETUP.md says how.

### Fixed
- `uv_add_guard.py` crashed on every Bash call under Python 3.10 (a module-level `import tomllib`), so the `uv add`
  reuse gates never ran. Without `tomllib` it now reads `pyproject.toml` with the project venv's Python. A test runs
  every plugin hook under Python 3.10, and ruff lints `plugins/**/*.py` at `py310`. (#370)
- A sourced ROS Humble put its Python 3.10 `launch_testing` pytest plugin into the venv's pytest, and the test stage
  died on `No module named 'lark'` before running a test. (#372)
- With `color.ui=always` (or a `color.grep`/`color.diff` setting, `diff.noprefix`, `diff.relative` or
  `diff.external`) in the git config, `dev test --affected` and the `dev stats` diff parsing read colour codes or
  wrong paths. (#374)

### Added
- An animated terminal demo of the full loop in the README, and the step after `claude` in the quickstart. (#368)

## v0.1.13 (2026-10-20)

Less issue and PR bookkeeping for the lead, from the #346 research ([issue-pr-automation.md](docs/research/issue-pr-automation.md)):
conflicts are caught at `dev pr` and right after each merge, reviewers post their own review, `board new` names
related issues, and `integrate --why` replaces diagnostic reruns.

### Upgrading a project
Run `uvx copier update --data harness_ref=v0.1.13`, then `uv sync && uv run dev docs && uv run dev check`. These can
need attention:
- **`dev pr` needs git 2.40 or later** on every machine that hands back work: it now runs `git merge-tree
  --write-tree` against `origin/main` and refuses, before pushing, a branch that conflicts (or one it cannot check).
  Ubuntu 22.04 ships 2.34. (#349; a doctor check is #356)
- **Reviewers post, the lead points.** `harness-ops:reviewer` and `harness-ops:research-auditor` post one COMMENT review
  whose first line is `Verdict: merge|send back|reconsider, round <N>, <sha>` and hand back at most 5 lines; the
  research auditor's verdict words changed from accept/return to merge/send back. With no PR yet, the auditor posts
  on the issue. A project's own reviewer agents (its `.claude` agents directory) still hand back findings: give them the same
  posting step, or the lead relays text as before. (#347)
- **Only the `gh` user's verdict review shows in full** in `board feedback` and `board brief`; anyone else's is cut to
  200 characters as before. (#347)
- `board new` fetches every issue once more (about 3 s) to print related issues. (#350)

### Added
- `dev pr` refuses a branch that conflicts with main, with the conflicted paths; after each merge `integrate` sends
  back every other open PR the new main conflicts with (`sent_back` in RESULT-JSON). (#349)
- `board new` prints up to 3 related issues (stdlib BM25 over title, Context and DONE WHEN) and pre-fills Refs; it
  never refuses. The lead skill closes duplicates with `gh issue close <n> --duplicate-of <m>`. (#350)
- `dev integrate <pr> --why` prints the PR's last recorded outcome, its reasons and failing gate lines, and whether
  the head moved since, without running anything or writing to GitHub. The gate's output is also kept in a log under
  the integrate state directory. (#348)
- Reviewer and research-auditor verdicts as one GitHub review; `board feedback`/`board brief` show it first, marked
  stale when its SHA is not the PR head. (#347)
- Research note [issue-pr-automation.md](docs/research/issue-pr-automation.md). (#346)

## v0.1.12 (2026-10-20)

`dev integrate` deletes a merged PR's local branch, a new `dev worktree prune` cleans up the rest, and two board and
doctor fixes.

### Upgrading a project
Run `uvx copier update --data harness_ref=v0.1.12`, then `uv sync && uv run dev docs && uv run dev check`. These can
need attention:
- **Merged branches are deleted.** After a merge, `integrate` deletes the PR's local branch when its tip is the merged
  head or an ancestor of it and no worktree has it checked out (rebases and bisects count); otherwise it keeps the
  branch and says why. Branches left from earlier merges: `uv run dev worktree prune --dry-run`, then without
  `--dry-run`. guard_bash's `git branch -D` refusal now points there. (#340)

### Added
- `dev worktree prune [--dry-run]`: deletes local branches whose merged PR (or a merged PR that replaced a closed one)
  contains every commit on them; skips main, branches with no PR or an open PR, and refuses when the PR list may be
  cut off. (#340)

### Fixed
- Issue keywords (`Closes`, `Refs`) inside inline code spans and fenced code blocks no longer link, close or move
  issues, in `board lint` and in integrate's board update. (#339)
- `dev doctor`'s "plugin installed" check counts only an install for this project (or user scope), not one for any
  other project on the machine. (#3)

## v0.1.11 (2026-10-20)

`dev integrate` waits for checks still running instead of refusing, a stacked-PR route auto mode allows, and setup
and doc-drift fixes (#321 follow-ups).

### Upgrading a project
Run `uvx copier update --data harness_ref=v0.1.11`, then `uv sync && uv run dev docs && uv run dev check`. These can
need attention:
- **integrate waits.** A lead no longer waits for green checks by hand: `integrate` waits up to `checks_wait_s` and
  ends in `waiting` on timeout; a second `waiting` on the same head carries `"again": true` and points to
  `--local-ci` or the owner. (#322, #305)
- **Stacked PRs.** A PR retargeted to main after its parent merged gets a cherry-pick route to a `<branch>-v2`
  instead of a rebase plus force push. (#305)

### Added
- `dev board brief` lists the `dev board new` form for out-of-scope follow-ups in its Commands section. (#324)

### Fixed
- `dev setup` prints WARN, not FAIL, when user settings register the same marketplace repository at another
  project's ref, naming both refs; another repository under that name still fails. (#327)
- agent-harness tracks its own `.claude/settings.json`, so the generated agent surface no longer depends on whether
  this machine ran `dev setup`. (#328)

### Changed
- `dev integrate` waits (bounded by `checks_wait_s`) for checks still running on the PR's own head when they are its
  only unfinished feedback, then judges them; a failing check, requested change or open thread still refuses at
  once, and a timeout ends in `waiting`, which a rerun resumes. Under `--local-ci` the required checks it stands in
  for are neither waited for nor judged there; the others (e.g. CodeQL) are. Not with `--override` or `--dry-run`.
  The lead skill no longer asks the lead to wait for green checks by hand. (#321, #322)
- researcher checks a repository that is not a registry package with authenticated
  `gh api repos/<o>/<r> --jq '{...}'` instead of curling `api.github.com` into a Python filter (60 requests/hour
  unauthenticated; 7.7 % of those calls failed). (#323)
- A second `waiting` on the same head carries `"again": true`, and its `RESULT` line points to `--local-ci` or the
  owner instead of another rerun. (#305)
- A stacked PR retargeted to main gets a route auto mode allows instead of `git rebase --onto` plus a force push: a
  `<branch>-v2` from main, its own commits cherry-picked by sha, a new PR via `dev pr`, the old one closed. (#305)

## v0.1.10 (2026-10-19)

Research-driven harness changes (#254, #282): shorter always-loaded rules, one hand-back and review contract,
explicit effort per agent, plugin skew detection, squash-only integrate, and a hard limit on hung tests.

### Upgrading a project
Run `uvx copier update --data harness_ref=v0.1.10`, then `uv sync && uv run dev docs && uv run dev check`. These can
need attention:
- **Plugin skew fails `doctor`.** `uv run dev doctor` exits 1 when Claude Code loaded a harness-ops build whose
  version or content digest differs from the pinned tag's (was a warning). `uv run dev setup` re-pins the plugin to
  the tag; `dev setup --repin-all` is the last resort and uninstalls the plugin from every other project. The
  SessionStart and SubagentStart hooks print the skew line. (#296, #310)
- **integrate squash-merges.** The squash commit is the PR title and body only, so put the trailers a commit needs
  in the PR body. Open PRs based on the merged branch are retargeted to main, with the `git rebase --onto` to run.
  In a public repository `dev pr` and `integrate` refuse a Claude session link or `Claude-Session:` trailer in the
  title, body or commit messages. The repository must allow squash merges; agent-harness itself is now
  squash-only. (#292, #295)
- **Compaction at 400k.** The template's `.claude/settings.json` sets `"autoCompactWindow": 400000`. (#258, #304)
- **Workers withhold tools.** builder sets `disallowedTools: Agent, Artifact`; tester and researcher also withhold
  `Skill`. The template leaves `enableArtifact` unset, so the lead keeps Artifacts. (#256, #311)
- **Effort per agent.** Every agent sets `effort` in its frontmatter (builder, reviewer, suite-auditor `medium`; the
  others `high`); the lead skill escalates per dispatch after a failure. (#259, #306)
- **One hand-back contract.** Every agent hands back at most 25 lines: Blocked on me, Changed, Found. (#263, #293)
- **Review verdict contract.** Findings are tagged Blocking, Nit, Pre-existing or Follow-up, and only Blocking
  returns a PR; from round 3 any Blocking finding means reconsider the approach. Each Blocking finding names a
  runnable probe that the builder commits as a test and reruns before each fix push. (#260, #309, #257, #315)
- **`dev lit search` coverage line.** Its first line is `discovery YYYY-MM-DD: OK|OK, partial|DEGRADED (...)` and it
  exits 1 on DEGRADED; the separate `dev lit status` step is gone from the research agents. (#266, #274)
- **Test timeout and gate deadline.** `pytest-timeout` is a dependency; `[tool.devkit] test_timeout_s = 300` fails a
  hung test (mark a slow one `@pytest.mark.timeout(n)`), and `gate_deadline_s = 3600` stops integrate's gate and
  kills its process group. (#43, #290)

### Added
- `dev agent-stats --cost`, `--reviews` and `--misses`: cost per merged issue reconciled with the cost records,
  review rounds per role, and candidate post-merge defects. (#255, #280)
- `dev eval --model/--effort/--agent/--label` arms with a check that the intended model ran, and a paired A/B
  report. (#82, #288)
- guard_bash denies `curl`, `wget` and WebFetch to the literature APIs `dev lit` wraps (`DEVKIT_LIT_RAW=1`
  overrides). (#227, #285)
- integrate refuses a merge that deletes a path another open issue owns; board lint reports deleted Owns as errors.
  (#230, #286)

### Changed
- HARNESS.md drops lines a hook enforces or another file repeats (543 -> 310 words, budget 320) and builder.md
  states that Edit and Write need a prior Read. (#267, #278)
- One-time owner-approved budget raise: lead `SKILL.md` 650 -> 720 words, `builder.md` 600 -> 650. (#267, #317)
- `dev pr` prints the PR URL and one status line; builders send the body with nothing piped after it. (#261, #273)
- read_guard windows Reads of persisted `tool-results/*.txt` outputs over 300 lines or 40 KB. (#265, #272)

## v0.1.9 (2026-10-15)

The owner can change the weekly quota cap on one machine without a PR: `! uv run dev quota-cap <0-100>`.

### Upgrading a project
Run `uvx copier update --data harness_ref=v0.1.9`, then `uv sync && uv run dev docs && uv run dev check`.
- **Machine-local quota cap.** `uv run dev quota-cap` prints the effective cap and its source; `<pct>` writes an
  override to `<git-common-dir>/devkit/quota_cap` (never committed, shared by all worktrees), `--clear` drops it.
  The spawn guard, `orient` and `status` use it over `[tool.devkit] quota_cap`. The Bash and Edit guards deny agents
  setting it. (#247)

## v0.1.8 (2026-10-14)

Research tools share one rate limit per user: sessions in different repositories on one machine no longer overrun
an API key together. The `Reuse:` line asks whether each new dependency does the job, and through which API.

### Upgrading a project
Run `uvx copier update --data harness_ref=v0.1.8`, then `uv sync && uv run dev docs && uv run dev check`. These can
need attention:
- **Rate limits move to a per-user directory.** `dev lit` and `dev reuse` keep their token buckets and shared
  cooldowns in `$XDG_STATE_HOME/devkit/lit` (default `~/.local/state/devkit/lit`), shared by every repository on the
  machine; the response cache stays in `<git-common-dir>/devkit/lit`. A project still on an older release keeps its
  own buckets, so update every project that searches with the same keys. SETUP.md lists every file devkit keeps
  outside a repository and how to remove it. (#241)
- **New fit clause in the `Reuse:` line.** Each new dependency needs `fit: <package> does <need> via <API>` (or
  `fit: unsure`) in a `Reuse:` line; `Reuse: none: harness adoption` on this update needs none. (#196)

### Added
- The `Reuse:` completion check refuses a new dependency without a fit clause, and the builder asks the fit question
  before `uv add`; the method is picked by a pre-registered eval in `software-discovery.md` §11. (#196)
- README cites The Semantic Scholar Open Data Platform (arXiv:2301.10140), as the Semantic Scholar API license asks.
  (#241)
- Research notes: recall of `dev lit search` against WebSearch and the arxiv MCP (#192), a pre-registered rerun of
  the discovery benchmark (#176), decision records and drift (#220), and builders' reuse trigger rate (#183).

### Changed
- Semantic Scholar is asked at 0.8 requests/s (was 1/s), below a key's 1/s across all endpoints. (#241)
- `dev reuse --from` builds the need from the symbol's name, its docstring's first sentence and its third-party
  imports only. (#175)

### Fixed
- `dev reuse check --json a b` and other option orders: bare words after an option join the need. (#175)
- The licence gate (G5) matches SPDX ids case-insensitively: `mit` and `apache-2.0` were HOLD. (#215)

## v0.1.7 (2026-10-13)

Reuse before build becomes a checked step: agents verify candidate libraries before they write code, `uv add` runs
the same gates, and the PR names what was weighed. The literature commands gain fields and citation chasing.

### Upgrading a project
Run `uvx copier update --data harness_ref=v0.1.7`, then `uv sync && uv run dev docs && uv run dev check`. These can
need attention:
- **New `uv add` guard (PreToolUse hook).** Each package named in `uv add` goes through `uv run dev reuse check`
  first. A name PyPI does not know, a malicious-package advisory or strong or network copyleft is refused; other
  findings are warnings, and an unreachable registry fails open with a warning. To allow a copyleft package, the
  owner lists it in `DEVKIT_ALLOW_COPYLEFT` (comma-separated) in the environment Claude Code runs in; an assignment
  inside the command does not count. (#172)
- **New `Reuse:` completion check.** A branch that adds a dependency to pyproject.toml or a new non-test module
  needs one `Reuse:` line in its PR summary: candidates with their `reuse check` results, the research note that
  weighed them, or `none: <reason>` (`Reuse: none: harness adoption` for this update). (#173)
- **Optional extra `semantic`.** `uv add 'agent-harness[semantic]'` installs model2vec, which `dev reuse` search
  uses to re-rank by meaning; without it the re-rank is BM25, and the output says which ran. (#29)

### Added
- `uv run dev reuse "<need>"` searches, gates and ranks maintained libraries and repositories, and
  `uv run dev reuse check <name>...` verifies named candidates (existence, malicious advisories, age, maintenance,
  licence, open advisories). The builder and researcher prompts name candidates first, then check them. Design and
  evidence in the research note `software-discovery.md`. (#29, #169, #179)
- `uv run dev lit get` returns authors, the open-access link and the full abstract, takes several ids, and batches
  OpenAlex lookups. (#174, #30)
- `uv run dev lit refs` and `uv run dev lit cited-by` chase citations backward and forward through OpenAlex. (#193)
- `uv run dev lit search --also` searches paraphrases too and merges the results by rank. (#194)
- `uv run dev cite-check` flags DOIs that Crossref marks retracted, withdrawn or removed; an expression of concern
  is a note. (#195)
- Ten pre-registered reuse-before-build trigger scenarios with their grader under evals/. (#183)
- The lead skill documents dispatching a builder onto another repository's issue. (#170)

### Fixed
- The licence gate reads a dual-licensed package as either licence (OR) and prefers the registry's SPDX
  expression, and it flags an undeclared licence list that mixes in strong copyleft. (#180, #182)

## v0.1.6 (2026-10-13)

A fix found adopting v0.1.5.

### Upgrading a project
Run `uvx copier update --data harness_ref=v0.1.6`, then `uv sync && uv run dev docs && uv run dev check`.

### Fixed
- `uv run dev cite-check` with no paths skips the research README.md, which the template ships since v0.1.5, as
  well as INDEX.md. Before, the first PR that brought the README in failed with `0 citations in 1 note(s)`. (#165)

## v0.1.5 (2026-10-13)

Round-2 hardening. The gate catches more ways to pass without doing the work, merging works without Actions
minutes, and the template now ships the generic files that projects had been writing by hand.

### Upgrading a project
Run `uvx copier update --data harness_ref=v0.1.5`, then `uv sync && uv run dev docs && uv run dev check`. Without
the flag the update keeps the stored v0.1.4 answer, and the devkit and plugin stay pinned there. These can need
attention:
- **New gate checks can fail a tree that passed under v0.1.4.**
  - Agent and skill frontmatter: a key outside the documented tables fails the gate, and a skill's `version:` key
    is now an error. Values outside the documented options fail too (`effort`, `isolation`, `memory`, `color`,
    `maxTurns`, `context`, `shell`). (#153)
  - Skill bash injection: an inline ``!`cmd` `` or the last line of a ```` ```! ```` block must end in `|| true` or
    in a `| head`/`| tail` pipeline, and it needs an allow rule. An unguarded one fails. (#153)
  - Test weakening: the gate flags removed tests or asserts and new skip/xfail (#55). It now also flags loosened or
    trivial asserts, a swallowed `AssertionError`, dropped parametrize cases, conftest and pytest/coverage config
    edits, golden-file edits, and patches of a name an assert calls (#127). The issue must record owner approval
    (`weakening-ok:`) for any of these.
  - Test floors: `[tests] min_tests` in `.devkit/ratchets.toml` (template default 1) and an optional
    `min_coverage`. Lowering either needs an owner-approved raise entry (#58). `xfail_strict = true` is on, so an
    xfail test that starts passing fails the run (#136).
  - `guard_bash` blocks destructive git and filesystem commands (#52), and read-only agents may not pass `git -c`
    (#145). Reading `core.hooksPath` with `git config --get` is now allowed; writing it is still refused (#45).
- **Files the template now ships that a project may already have locally.** `copier update` can report a conflict
  for each one. Keep your version or take the template's, and remove any conflict markers or `.rej` files:
  .devkit/HARNESS.md, docs/PROMPTS.md, docs/specs/multi-agent.md, scripts/claude-memory.sh, evals/README.md and
  evals/scenarios/, CONTRIBUTING.md, SECURITY.md and .editorconfig (sources under [template/](template)). `CHANGELOG.md`,
  `CLAUDE.md` and `README.md` are project-owned, and the update never touches them.
- **CLAUDE.md split.** Replace the generic sections of your CLAUDE.md with the line `@.devkit/HARNESS.md`, once,
  by hand ("Updating a project" in [README.md](README.md)). (#22)
- **Dependency pin.** The dev group now requires `agent-harness @ git+…@<tag>`, a direct reference, so a
  `--no-sources` resolve cannot pick the unrelated `agent-harness` on PyPI. (#61)

### Gate and checks
- Test-weakening check, extended to 11 kinds (#55, #127). Test-count and coverage floors, with report-only diff
  coverage (#58). `xfail_strict` on and higher floors in this repository (#136). Per-test JUnit outcome and
  duration history for audits (#121).
- Frontmatter allowlists match the documented agent and skill fields, with value and injection checks (#153).
- The word budget counts the rules and commands files under a project's `.claude/` (#44).
- Free secret and code scanning: a gitleaks hook and ruff `S` rules (#15).
- cite-check no longer reads DOI fragments as arXiv ids and resolves DataCite (Zenodo) DOIs (#35).

### Board, integrate and CI
- Integrate blocks on failing checks, unresolved review threads and requested changes (#39). Merge hygiene:
  stale branches are updated automatically, conflicts go back to the builder, and union merge applies only to
  append-only files (#38). After a push, integrate waits for every check on the new tip (#72).
- Merging works with no Actions minutes: the local gate on the merged tree posts the required check contexts (#76).
- The board uses GitHub's native sub-issues and blocked-by relationships (#64). `board lint` checks issue
  conventions and fixes the mechanical ones with `--fix` (#74).
- Template `gate.yml`: one concurrency group per PR or SHA, and citations folded into check (#57).
  `maintenance.yml` no longer fails on an issue body over 65,536 characters (#120).
- `spawn_guard` covers workflow agents, and a jq error can no longer block every spawn (#85).

### Plugin
- Agents and skills use the documented frontmatter: `maxTurns` and `color` on every agent, `isolation: worktree`
  for architect and suite-auditor, `when_to_use` on skills, `$ARGUMENTS` for research, and a `dev status`
  preload for lead (#153).
- New suite-auditor agent for a size-tiered test-suite audit, held read-only by `guard_bash` (#114, #146).
- Builder and tester prompts forbid special-casing test inputs (#143). A fix-now rule for small finds, and
  follow-up triage before integrate (#154).
- agent-stats no longer undercounts output tokens (it was 4 to 13 times low) (#53).

### Template
- CLAUDE.md is split into a project-owned CLAUDE.md and the template-owned .devkit/HARNESS.md (#22).
- Standard repository files: CONTRIBUTING, SECURITY, `.editorconfig` and CHANGELOG (#81). Routine prompts, the
  memory transfer script, the multi-agent spec, agent-surface evals and more read-only allow rules (#115).

### Research and internals
- New notes: [test-suite design](docs/research/test-suite-design.md) (#112),
  [architecture consolidation](docs/research/architecture-consolidation.md) (#111, #138),
  [fix now or defer](docs/research/fix-now-vs-defer.md) (#149),
  [test floors and coverage](docs/research/test-floors-and-coverage.md) (#58) and
  [free security scanning](docs/research/free-security-scanning.md) (#15).
- devkit: shared HTTP-get and atomic-write helpers (#139), and the import cycle through `cli` is gone (#140).
