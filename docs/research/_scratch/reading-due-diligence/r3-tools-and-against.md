# r3: PDF-to-text tools, and the case against more enforcement (#708, round mode)

Search coverage: discovery 2026-11-30: OK, partial (s2 down; openalex answered) (worst line; other searches OK with openalex and s2)

Two parts. (A) Which free tool turns a paper PDF into text with tables, equations and sections intact, and which one
devkit should take. (B) The contrarian seat: the strongest case against "add enforcement: read receipts, extraction
cards, entailment checks, more auditing".

## A. Tools

### A1. What each tool is, measured (tables and formulas)

Benchmarks first, because they decide less than they seem to (A2).

- OmniDocBench (CVPR 2025) scores end-to-end page parsing on text edit distance, formula CDM and table TEDS. Its own
  conclusion for the paper genre is that general VLMs trail pipelines on standard documents such as academic papers but generalise better to unusual ones: "general VLMs often lag behind specialized pipelines and expert models on standard documents" (SOURCED, [OmniDocBench: Benchmarking Diverse PDF Document Parsing with Comprehensive Annotations](https://arxiv.org/abs/2412.07626), Ouyang et al. 2025, CVPR, §5.1) `single-source`
  against: "OmniDocBench ranking instability academic papers" → RankShift (A2) finds the academic-paper stratum ranks tools almost unrelated to the aggregate.
- Leaderboard rows, English pages, OmniDocBench v1.0 (SOURCED, [OmniDocBench README, branch v1_0](https://github.com/opendatalab/OmniDocBench/tree/v1_0), fetched 2026-11-30 with `gh api`; maintainer-run, not peer-reviewed):

| Tool (version) | Text edit (lower better) | Formula CDM | Table TEDS |
|---|---|---|---|
| MinerU pipeline 2.1.1 | 0.072 | 79.2 | 77.4 |
| Marker 1.7.1 | 0.085 | 79.0 | 67.6 |
| Docling 2.14.0 (default, formula enrichment off) | 0.416 | not scored (formula edit 0.999) | 61.3 |
| Nougat | 0.365 | 15.1 | 39.9 |
| olmOCR (sglang) | 0.097 | 74.3 | 68.1 |
| Gemini 2.5 Pro (general VLM) | 0.055 | 80.0 | 85.8 |

- On the current v1.6 board (1,651 pages; Overall = mean of (1 − text edit)·100, table TEDS, formula CDM) the
  rows are MinerU pipeline 86.47, olmOCR 85.74, Marker 78.44 (table TEDS 65.77), Gemini 3 Pro 92.91, Gemini 3 Flash
  92.62, GPT-5.2 86.59 (SOURCED, [OmniDocBench README, main](https://github.com/opendatalab/OmniDocBench), fetched
  2026-11-30). Docling, pymupdf4llm, GROBID and Claude have no v1.6 row.
- olmOCR-Bench (Allen AI, 1,400 documents, 7,000+ unit tests): arXiv-math pages / tables: Marker 1.10.1 83.8 / 72.9,
  MinerU 2.5.4 76.6 / 84.9, olmOCR v0.4.0 83.0 / 84.9 (SOURCED, [olmocr README](https://github.com/allenai/olmocr),
  fetched 2026-11-30; benchmark built by a competitor's authors).
- ParseBench (enterprise pages, built by LlamaIndex, a vendor of one of the ranked parsers): tables / content
  faithfulness: Docling 2.73.1 66.4 / 66.9, Claude Haiku 4.5 77.2 / 78.7, Gemini 3 Flash 89.9 / 86.2. Its summary:
  "VLMs tend to excel at content-level understanding, while specialized parsers tend to excel at structure- and layout-aware extraction" (SOURCED, [ParseBench: A Document Parsing Benchmark for AI Agents](https://arxiv.org/abs/2604.08538), Zhang et al. 2026, arXiv (its Table 6 labels LlamaParse "Ours"), §4.2) `single-source`
  against: "ParseBench vendor bias LlamaParse" → no independent replication found; business documents, not papers.
- CPU speed, Docling's own report (8 x86 vCPU, no GPU; old Marker v1): Docling 3.1 s/page, MinerU 3.3, Marker over 16 on x86 CPU: "while Marker needs over 16 sec/page" (SOURCED, [Docling: An Efficient Open-Source Toolkit for AI-driven Document Conversion](https://arxiv.org/abs/2501.17887), Livathinos et al. 2025, arXiv, §5.4) `single-source`
  against: "marker CPU throughput pages per second benchmark" → Marker 2.x claims 23.6 pages/s on CPU in `fast` mode and docling at 67.5 against its 78.6 on its own OmniParseBench (SOURCED, [marker README](https://github.com/datalab-to/marker), vendor numbers, unreplicated).
- GROBID 0.9.0 on 1,943 PMC PDFs: section titles F1 70.0 strict / 75.2 soft, table titles 57.3 / 79.8, 0.75 s per PDF
  (GPU) or 0.24 s (CRF only, 4 CPUs) (SOURCED, [GROBID PMC benchmark](https://github.com/kermitt2/grobid/blob/master/doc/benchmarks/Benchmarking-pmc.md)).
  It scores no table cells and no formula LaTeX: it finds structure and references, not table contents or math.
- pymupdf4llm emits a formula as an image reference: `picture`/`formula` boxes become `![](...)` in `to_markdown`
  (SOURCED, [pymupdf4llm API reference](https://github.com/pymupdf/pymupdf4llm), via context7).
- Docling's formula LaTeX is off by default: `do_formula_enrichment = False` (SOURCED, [docling pipeline_options.py](https://github.com/docling-project/docling/blob/main/docling/datamodel/pipeline_options.py), via context7). That is why its v1.0 formula row is empty.

### A2. Why the leaderboards decide less than they seem to

Rankings on OmniDocBench shift with the scoring choices, and they shift most for academic papers: "dots.ocr ranks first overall but only tenth within the academic_literature stratum, a nine-position difference." (SOURCED, [RankShift: Evaluating Ranking Instability Across Benchmark Dimensions in Document Parsing](https://arxiv.org/abs/2611.10679), Afolabi and Lee 2026, arXiv, §4.3) `single-source`
against: "document parsing benchmark ranking stability" → no contrary result; the same paper finds the cross-dataset shift (OmniDocBench to Real5 scans) stable, τ = 0.80.

Mean Kendall τ across page-type strata is 0.475 [0.279, 0.646] (SOURCED, same paper, §4, Table 2). So an aggregate
rank says little about how a tool reads the 3-10 arXiv papers a note cites. Only a local probe on our own papers
decides (BELIEVED).

### A3. Licence, install weight, maintenance

From `uv run dev reuse check` and `gh api` on 2026-11-30 (VERIFIED, both commands' output):

| Tool | Code licence | Model weights | Install | GPU needed | Maintenance | reuse gate |
|---|---|---|---|---|---|---|
| pypdf (today) | BSD-3-Clause | none | pure Python | no | 246 contributors, 50 releases/yr | PASS |
| docling 2.155.0 | MIT | Apache-2.0 / CDLA-Permissive-2.0 (HF cards) | `docling-slim[standard]` pulls torch (the 2.15.0 cp312 x86_64 wheel alone is 539 MB, plus CUDA wheels on Linux) | no (3.1 s/page CPU) | 71k stars, 106 releases/yr, pushed 2026-11-30 | PASS |
| marker-pdf 2.2.1 | Apache-2.0 | modified OpenRAIL-M: free under $5M funding/revenue, paid above | ONNX, no torch in its base requirements; pulls anthropic, openai, google-genai SDKs | no in `fast` mode | 41k stars, pushed 2026-11-28 | PASS (code only; the weights' terms are not checked by the gate) |
| mineru 4.2.3 | MinerU Open Source License (not OSI) | | onnxruntime, gradio, fastapi, modelscope | optional | 84k stars, 79 releases/yr | HOLD (licence) |
| pymupdf4llm | AGPL-3.0 | | PyMuPDF | no | 2.3k stars | FAIL (network copyleft) |
| nougat-ocr | MIT | CC-BY-NC (BELIEVED, not re-fetched) | torch | yes in practice | last release 2023-10-04 | HOLD (dormant 1,154 days) |
| GROBID | Apache-2.0 | | Java server (Docker); the Python client's licence is "Other" | no | 5.3k stars, pushed 2026-11-29 | client HOLD |
| Claude native PDF read | n/a | n/a | none | n/a | | n/a |

Marker's weights terms: "Our model weights use a modified AI Pubs Open Rail-M license (free for research, personal use, and startups under $5M funding/revenue)" (SOURCED, [marker README](https://github.com/datalab-to/marker)). A harness every project pins cannot assume every project is under that line (BELIEVED).

### A4. The vision read: what Claude sees, and what it leaves behind

- API: "The system converts each page of the document into an image." and "The system extracts the text from each
  page and provides it alongside that page's image." Each page costs 1,500-3,000 text tokens plus at most 1,568
  visual tokens (SOURCED, [PDF support, Claude API docs](https://platform.claude.com/docs/en/build-with-claude/pdf-support), fetched 2026-11-30).
- Probe (BELIEVED: observed by hand on 2026-11-30, script in the session scratchpad, not committed). I fetched PPO
  (1707.06347) and the Transformer paper (1706.03762) through dev lit's arXiv bucket and read one page of each with
  Claude Code's Read tool. pypdf gave `clip(rt(θ), 1 □ϵ, 1 + ϵ)` and `39.2 1.0 · 1020`. The rendered page read
  `clip(r_t(θ), 1−ε, 1+ε)` correctly, put 39.2 under EN-FR and 1.0·10^20 under the EN-FR FLOPs column, and showed
  that the Transformer (base) cost of 3.3·10^18 spans both FLOPs columns. That is the column ambiguity #698 found.
  Two papers, two probes: this shows the failure is fixable, not a rate.
- What it leaves behind: in Claude Code the Read result of a PDF page was an image only, no text (observed). A vision
  read therefore produces nothing cite-check can match a quote against; the proof has to be a re-read by a second
  agent (the auditor) or a transcription that is then checked against pypdf's text with numbers normalised (BELIEVED).

### A5. Recommendation for devkit

1. **Add no parser to devkit's core.** Keep stdlib + pypdf. The order #698 set stays: LaTeX source
   (`get_paper_latex_section`), then arXiv HTML (LaTeXML) as `dev lit read` serves it, then, for PDF-only papers, the
   rendered page read by Claude (zero install; ~3-4.6k tokens per page). Every candidate that reads tables and math
   well costs either torch (docling, about 0.5 GB+), restricted weights (marker), a non-OSI or copyleft licence
   (MinerU, pymupdf4llm), a Java server (GROBID) or a dormant project (Nougat).
2. **If a batch converter is ever needed** (many PDF-only papers in one note), take **docling** as an opt-in run,
   never a dependency: `uv run --with docling` with `do_formula_enrichment = True`. It is the only candidate that is
   permissive for code and weights, runs on CPU (3.1 s/page, its own measurement), and is actively maintained. Its
   default table accuracy is the weakest of the pipelines on OmniDocBench v1.0 (61.3 TEDS against Marker 67.6 and
   MinerU 77.4), so it is a fallback for prose and structure, not the reader of record for a table cell.
3. **Decide by a local probe, not a leaderboard** (A2): before adopting anything, rerun
   `_scratch/paper-fidelity/fidelity.py`'s probes plus 10 PDF-only papers from merged notes through pypdf, docling
   and the vision read, scored cell-by-cell against the LaTeX where it exists. Filed as an open gap below.

## B. Contrarian seat: against "add enforcement"

The leading answer adds checks: read receipts, extraction cards, entailment checks and more auditing. The case below
is the strongest one I can make against it, with numbers. The weak points come last (B6).

### B1. Self-attested checklists do not change behaviour

- IICARus, a blinded RCT at PLOS ONE, randomised 1,689 manuscripts (762 published) to an emailed request for a completed ARRIVE checklist or to standard handling. Full compliance was 0 in both arms, and one of 38 sub-items improved (from the abstract: dev lit's parse of this PDF repeats one heading for four sections, so the results section cannot be addressed by locator, a parser gap that matters to #708). The checklists were never checked against the manuscripts, and the authors conclude that a request alone is not enough: "Editorial checks of compliance and further measures to mandate checklist completion may be required" (SOURCED, [A randomised controlled trial of an Intervention to Improve Compliance with the ARRIVE guidelines (IICARus)](https://doi.org/10.1186/s41073-019-0069-3), Hair et al. 2019, Research Integrity and Peer Review, §Conclusions) `single-source`
  against: "mandated reporting checklist improved compliance Nature journals" → the paper itself cites a Nature-journals change that did improve reporting when completion was mandated and editors checked it; not fetched.
- Lesson for the harness: an extraction card the researcher fills in about their own reading is the PLOS checklist.
  It is self-attested and, by IICARus, theatre unless something else checks it against the source (BELIEVED, by
  analogy from manuscripts to agents).
- Mandated surgical checklists in Ontario (101 hospitals, about 215,000 procedures): mortality 0.71% → 0.65%, OR 0.91
  (0.80-1.03); complications 3.86% → 3.82% ([Introduction of Surgical Safety Checklists in Ontario, Canada](https://doi.org/10.1056/nejmsa1308261), Urbach et al. 2014, NEJM) `abstract-only`, so these numbers are context, not evidence.
- Alerts are overridden "in 49% to 96% of cases" ([Overriding of Drug Safety Alerts in Computerized Physician Order Entry](https://doi.org/10.1197/jamia.m1809), van der Sijs et al. 2006, JAMIA) `abstract-only` (Europe PMC full text answered HTTP 500 twice).

### B2. The harness's own enforcement already shows the pattern (VERIFIED)

`uv run dev cite-check --all` over the 22 merged notes on 2026-11-30 (output saved in the session scratchpad):
904 citations, **260 problems**, the same count #698 recorded. By kind:

| Problem | Count | Share |
|---|---|---|
| no `against:` line | 131 | 50% |
| SOURCED claim on a paper has no verbatim quote | 105 | 40% |
| quote has no locator | 10 | 4% |
| no full text reachable, tag `abstract-only` | 5 | 2% |
| numeric claim rests on the abstract, full text reachable | 5 | 2% |
| quote too short | 2 | 1% |
| limitation claim rests on the abstract | 1 | 0.4% |
| locator not in the outline | 1 | 0.4% |
| **a quote not found in its source** | **0** | 0% |

- 236 of 260 (91%) are missing form, not wrong substance: the format rules flag absence, and most of these lines
  predate the rules (cite-check is strict only on changed lines). The checks that test substance flagged 6 claims
  (numeric or limitation claims resting on an abstract).
- Over the 22 notes: 135 SOURCED paper claims, 30 carry a quote, 71 are abstract-only, and **7** have a quote matched
  inside the full text (cite-check's per-note counts, summed).
- Where quotes exist they match: in the researcher-effort pilot, "nearly all their 25+ character quotes appear verbatim
  in what the trial fetched (35/35, 13/13, 15/16)" (VERIFIED in [researcher-effort.md](../../researcher-effort.md) §0).
  A verbatim-quote rule polices the failure that is already rare; the costly failure (a true quote that does not
  support the claim, or a number read off the wrong column) passes it.

### B3. Receipts and quotes are gameable: a matching quote does not prove the reading

- Post-rationalisation: a model writes the claim first, then attaches whatever passage looks close. In the original
  study, the model cited planted documents in 12% of random cases, 57% when the plant went into a relevant but uncited document and 55% into a document cited for something else: "the number of adversarial documents cited is much higher when forging relevant but uncited documents" (SOURCED, [Correctness is not Faithfulness in RAG Attributions](https://arxiv.org/abs/2412.18004), Wallat et al. 2024, ICTIR 2025, §5)
  against: "post-rationalization RAG citations controlled reproduction" → the controlled reproduction below finds the effect real but smaller, and shows that one of the original's raw rates was a sampling artefact.
- With a no-planting control, the attributable rate is 2.9-14.8% across four datasets: "On the Wikipedia-based datasets that rate means roughly one cited sentence in seven points at a passage whose only tie to the claim is four words we pasted in." (SOURCED, [Attributable Post-Rationalization in RAG Citations: A Controlled Reproduction and an RLVR Comparison](https://arxiv.org/abs/2609.23053), Khan and Bhuyan 2026, arXiv, §5.2)
  against: "post-rationalization citation faithfulness replication" → two independent studies agree that it exists; they disagree on size (57% raw vs 3-15% controlled). Take the controlled figure.
- A read receipt ("cite-check requires the cited section was fetched") shows that a fetch happened. It cannot show
  the claim came from the fetch: the researcher can write the claim, then fetch the section and pick a sentence. That
  is the post-rationalisation path above, and the receipt passes it (BELIEVED).
- Surface checks stay green while facts fail. In a 14-model deep-research study, links worked and pages were relevant
  at every search depth, but factual support fell: "Critically, Link Works and Relevant Content remain above 92% at all search depths" (SOURCED, [Cited but Not Verified: Parsing and Evaluating Source Attribution in LLM Deep Research Agents](https://arxiv.org/abs/2605.06635), Onweller et al. 2026, arXiv, §4.3) `single-source`
  against: "deep research agents citation factual accuracy evaluation" → no replication found; the judge is an LLM calibrated by human review (its §5 limitation), and the per-depth n is not reported in the sections read.

### B4. Entailment checkers miss a fifth of unsupported claims

- AttributionBench (7 datasets): zero-shot GPT-4 scores 77.5-84.3 macro-F1 on the out-of-distribution sets, with
  false positives (it says "supported" when it is not) of 8.0-23.9%. The authors conclude "simply scaling up and fine-tuning models on ID data isn’t the solution to producing a strong attribution evaluator model for practical use" (SOURCED, [AttributionBench: How Hard is Automatic Attribution Evaluation?](https://arxiv.org/abs/2402.15089), Li et al. 2024, Findings of ACL, §4.1) `single-source`
  against: "LLM attribution evaluation accuracy 2026 frontier models" → no newer benchmark read; 2024 models, so today's error is probably lower (ASSUMED).
- 66.0% of its sampled evaluator errors are "fine-grained information insensitivity" (§5): exactly the "39.2 is EN-FR
  not EN-DE" class #698 found. An entailment pass on such a claim is the false comfort the leading answer is meant to
  remove (BELIEVED).
- LLM judges can be steered by surface tokens: "Thought process:" and similar "master keys" raised false positives to
  60-90% on open models. Claude-4 resisted well (0.7% average, 11.3% worst cell). Quote: "In summary, our results highlight the pervasiveness of the hacking phenomenon and the vulnerabilities of current LLM-as-a-judge systems, even in state-of-the-art commercial models." (SOURCED, [One Token to Fool LLM-as-a-Judge](https://arxiv.org/abs/2507.08794), Zhao et al. 2025, arXiv, §3.3.1) `single-source`
  against: "LLM judge master key false positive Claude" → the paper's own Table 1 shows the frontier Claude judge near 0-4% average FPR, so this threat is weak for our model.

### B5. What it costs, against what it catches

- Local prices: an auditor run costs $0.93-1.48; a researcher run $2.84-4.47 median-to-mean (SOURCED,
  [researcher-effort.md](../../researcher-effort.md) §3, from repo-E transcripts). Researchers are already 50% of
  harness spend (VERIFIED in [harness-efficiency.md](../../harness-efficiency.md) §0). One extra audit per note adds
  about 20-50% to research cost; an entailment `claude -p` call per claim at today's 14-call eval scale is capped at
  $5 per run (VERIFIED in [research-eval.md](../../research-eval.md) §0).
- More review rounds did not catch escapes: "extra rounds caught none of the 6-9 % of reviewed PRs that later needed
  a fix" (VERIFIED in [harness-efficiency.md](../../harness-efficiency.md) §0, code review, not research audit).
- The human baseline: across 46 studies (about 32,000 quotations), 16.9% (14.1-20.0) of quotations in medicine are
  wrong, 8.0% major, with no trend in 40 years of peer review: "we found that one in every 6 quotations is incorrect, half of them in a major way and without improvement during the last 40 years" (SOURCED, [Systematic review and meta-analysis of quotation inaccuracy in medicine](https://doi.org/10.1186/s41073-025-00173-z), Baethge and Jergas 2025, Research Integrity and Peer Review, §Conclusion) `single-source`
  against: "quotation accuracy medical journal articles meta-analysis" → the authors' earlier 2015 meta-analysis (28 studies) is the predecessor; restricted to those studies this one gets 17.0%.
  So "zero factual errors about sources" is a target no human process has hit. Layered review has not moved the rate
  in four decades (BELIEVED: the meta-regression shows no time trend; it does not test any single intervention).

### B6. The other lever: fewer claims, smaller notes, a known-answer eval

- Accuracy falls with breadth. In the same deep-research study, factual support fell as search depth grew: Claude Opus
  4.6 from 80.0% (2 tool calls) to 57.9% (150), GPT-5.4 from 78.6% to 16.7%. In their words: "Across both models, Fact Check accuracy drops approximately 42% on average from minimal" (SOURCED, [Cited but Not Verified: Parsing and Evaluating Source Attribution in LLM Deep Research Agents](https://arxiv.org/abs/2605.06635), Onweller et al. 2026, arXiv, §4.3) `single-source`
  against: "search depth tool calls factual accuracy deep research" → no replication found (see B3); the same study's §4.2 adds that providers citing more score lower, and calls selective citation the better strategy.
- Errors grow with length: "Across all LMs, the later part of the generation has significantly worse precision." (SOURCED, [FActScore: Fine-grained Atomic Evaluation of Factual Precision in Long Form Text Generation](https://arxiv.org/abs/2305.14251), Min et al. 2023, EMNLP, §3.4) `single-source`
  against: "long-form factuality position later sentences" → not searched further; biographies, not research syntheses.
- Our notes are long: the 22 merged notes average about 5,200 words (115k in total, `wc -w`), with 135 SOURCED paper
  claims (VERIFIED, counted 2026-11-30). A note whose recommendation rests on 3-5 paper claims, each read in full,
  quoted and re-read by the auditor, is checkable by hand. A note with 30 claims gets sampled, and a sample of 2 per
  question (research-eval's default) misses most bad claims (ASSUMED: unmeasured).
- A known-answer eval measures the outcome; receipts measure the process. `dev eval research` already exists: 7
  questions, 137 gold works, a claim audit of 14 `claude -p` calls capped at $5, but **no baseline recorded** because
  the guard refused the command (VERIFIED in [research-eval.md](../../research-eval.md) §0). Seeding it with planted
  errors (a swapped table column, an abstract-only number, a limitation omitted) and scoring whether the auditor
  catches them would show which mechanism earns its cost. That is the measurement the leading answer lacks (BELIEVED).
- An owner spot-check of 1-2 recommendation-driving claims per note is the one check that is independent of the model
  family that wrote the note (BELIEVED; no measurement of owner catch rate exists here).

### B7. Where the contrarian case is weak

- IICARus's own authors say checks that are enforced by someone else may work ("Editorial checks of compliance and
  further measures to mandate checklist completion may be required", Conclusions). The deterministic part of cite-check
  is that kind of check: it costs no model call, and in the #698 replay it re-read 96 papers with zero false changes
  ([lit-search-quality.md](../../lit-search-quality.md) §10). The case is against self-attested receipts and cards,
  not against machine checks of the source.
- The 71 abstract-only claims and only 7 quotes matched in full text (B2) show that, without enforcement, researchers
  did not read full text. Enforcement of *reading* is not proven useless, only enforcement of *form*.
- The deep-research and AttributionBench numbers come from 2024-2026 models and settings that differ from ours; the
  harness's Opus 5.5 with a fetched source may do much better (ASSUMED).

### B8. What the contrarian would do instead (ranked)

1. **Fewer, load-bearing claims.** Cap the SOURCED paper claims that drive a recommendation, e.g. at most 5 per note.
   Each one is read in its section, quoted, and re-read by the auditor from the LaTeX, HTML or rendered page. Other
   context gets a link and no recommendation weight.
2. **Measure with planted errors before adding mechanisms.** Record the `dev eval research` baseline, then add 10-20
   planted source errors; any new mechanism must raise the catch rate on them at a stated $ per caught error.
3. **Keep only checks that read the source themselves** (deterministic quote match, the #699 table-cell check). Do not
   add self-attested receipts or extraction cards: the evidence says they turn into form-filling (B1, B2).
4. **Owner spot-check** of the single most load-bearing claim per note, logged so its catch rate can be measured.

## Open gaps

- No head-to-head of pypdf vs docling (formula enrichment on) vs the vision read on our own PDF-only papers,
  scored cell by cell against LaTeX. Needed before any parser decision (A5.3). DONE WHEN 10+ PDF-only papers cited by
  merged notes are scored, with the script under `_scratch/`.
- The share of cited papers that are PDF-only (no LaTeX source, no HTML) is unknown; it sizes the whole of part A.
- No catch rate for any mechanism on planted errors (B8.2); the `dev eval research` baseline is still unrecorded.
- Claude (any version) has no OmniDocBench row; the only Claude parsing number read here is Haiku 4.5 on ParseBench
  (business pages).

## Sources fetched (2026-11-30)

- [OmniDocBench](https://arxiv.org/abs/2412.07626) LaTeX §5.1 and Table 2 via the arxiv MCP; README main, v1_0 and v1_5 branches via `gh api`.
- [ParseBench](https://arxiv.org/abs/2604.08538) §4.2, Table 1, Appendix C.1.
- [Docling technical report](https://arxiv.org/abs/2501.17887) §5.2, §5.4.
- [RankShift](https://arxiv.org/abs/2611.10679) §4, §4.3.
- [olmocr README](https://github.com/allenai/olmocr), [marker README](https://github.com/datalab-to/marker), [GROBID PMC benchmark](https://github.com/kermitt2/grobid/blob/master/doc/benchmarks/Benchmarking-pmc.md); docling and pymupdf4llm docs via context7; PyPI JSON for docling, docling-slim, marker-pdf, mineru, torch; Hugging Face model cards for docling weights.
- [PDF support, Claude API docs](https://platform.claude.com/docs/en/build-with-claude/pdf-support).
- [IICARus](https://doi.org/10.1186/s41073-019-0069-3) full text (PDF); [quotation inaccuracy meta-analysis](https://doi.org/10.1186/s41073-025-00173-z) full text (PDF).
- [Correctness is not Faithfulness](https://arxiv.org/abs/2412.18004) §5; [controlled reproduction](https://arxiv.org/abs/2609.23053) §5.1, §5.2; [Cited but Not Verified](https://arxiv.org/abs/2605.06635) §3.4, §4.1-4.3, §5; [AttributionBench](https://arxiv.org/abs/2402.15089) §4.1, §5; [One Token to Fool LLM-as-a-Judge](https://arxiv.org/abs/2507.08794) §3.3.1; [FActScore](https://arxiv.org/abs/2305.14251) §3.4.
- Abstract only: [Ontario surgical checklists](https://doi.org/10.1056/nejmsa1308261) (NEJM 403), [Overriding of Drug Safety Alerts in Computerized Physician Order Entry](https://doi.org/10.1197/jamia.m1809) (Europe PMC 500).
- Local: `uv run dev cite-check --all` over all 22 notes; `uv run dev reuse check` on 7 packages; `gh api` on 7 repositories.
