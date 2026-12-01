# r3: how open research agents read sources and verify claims (#837, round mode)

Search coverage: discovery 2026-12-01: OK, partial (s2 down; openalex answered) (the worst line, on all 13 `dev lit search` calls; three also had crossref answer). note: s2 was rate limited all round, so recall rests on OpenAlex; the Nature version of OpenScholar (doi:10.1038/s41586-025-10072-4) was not fetched, its arXiv v1 was read.

Sub-question: how do the best open research and deep-research agents of 2025-2026 read sources and verify claims
(full-text retrieval, citation verification, claim-evidence entailment, fact-checking loops, provenance), and how do
their measured results compare with this harness's? The harness side is
[reading-due-diligence.md](../../reading-due-diligence.md) v1.2: 17 of 18 planted errors caught at Blocking with 0 of
24 primary false alarms on 2 notes (§4.3.1), and 24 % of newly cited papers read in full text by researchers (§2.1).

## Systems read (clones are read-only, never run)

| Repository | Stars, last push (GitHub API, 2026-12-01) | Licence | SHA read | Paper read |
|---|---|---|---|---|
| Future-House/paper-qa (PaperQA2) | 9,717; 2026-11-30 | Apache-2.0 | c692d0d | arXiv 2409.13740v2 §2-5 |
| AkariAsai/OpenScholar | 1,698; 2025-08-13 | Apache-2.0 | 0e9b8fb | arXiv 2411.14199v1 §2.2, §4.3, B.3.3 (LaTeX for the ablation) |
| stanford-oval/storm | 31,985; 2025-09-30 | MIT | fb951af | arXiv 2402.14207v2 §5.1, C.3 |
| assafelovic/gpt-researcher | 31,009; 2026-11-28 | Apache-2.0 | 38bfe68 | none (no paper); repo evals read |
| allenai/ai2-scholarqa-lib | 291; 2026-11-16 | Apache-2.0 | 19e6827 | none read |
| bytedance/deer-flow (not cloned; one file via `gh api`) | 86,023; 2026-12-01 | MIT | 22c2ca6 | none |

Also read for measured verifiers: BibAgent (arXiv 2601.16993v2), Hirsch et al. (2608.24306v1 §7), Goo et al.
(2607.20527v1 §5.5). Not examined: langchain-ai/open_deep_research (archived), dzhng/deep-research,
Alibaba-NLP/DeepResearch, jina-ai/node-DeepResearch, MiroMindAI/MiroThinker, SakanaAI/AI-Scientist-v2.

## Findings

### F1. Reading is a pipeline stage there, an agent choice here

- PaperQA2 reads full text by construction: every candidate paper is parsed and chunked, and a "Gather Evidence" tool has an LLM summarise and score each of the top-k chunks for the question (RCS): "RCS prevents irrelevant chunks from appearing in the RAG context by summarizing and scoring the relevance of each chunk" (SOURCED, [Language agents achieve superhuman synthesis of scientific knowledge](https://arxiv.org/abs/2409.13740v2), Skarlinski et al. 2024, arXiv v2, §2) `single-source`
  against: "contextual summarization reranking evidence RAG scientific papers ablation" → no replication or contrary result in the first 6 (OpenAlex)
- The depth of that read is what mattered in their ablations, and a weak summariser is worse than none: "smaller models (GPT-3.5-Turbo (RCS), Llama3 (70B)) decrease overall accuracy when used for RCS, relative to not using a model at all"; "In summary, having a deep (>10) RCS ranking list, with a high-performing LLM, was crucial in achieving human-level accuracy on LitQA2." (SOURCED, [Language agents achieve superhuman synthesis of scientific knowledge](https://arxiv.org/abs/2409.13740v2), Skarlinski et al. 2024, arXiv v2, §3) `single-source`
  against: "PaperQA2 LitQA2 replication independent evaluation" → no independent replication found in the first 6 (OpenAlex); the ablations are the authors' own, n = 3 runs
- The code's per-chunk prompt asks for numbers and verbatim quotes, and the answer step is told to wait for five pieces of evidence: "Stay detailed; report specific numbers, equations, or direct quotes" (SOURCED, [paper-qa prompts.py L11](https://github.com/Future-House/paper-qa/blob/c692d0dfeac4a0296599f7fe21a253a58b7ac12a/src/paperqa/prompts.py#L11), FutureHouse, SHA c692d0d); "Aim for at least five pieces of evidence from multiple sources before invoking this tool." (SOURCED, [paper-qa agents/tools.py L328](https://github.com/Future-House/paper-qa/blob/c692d0dfeac4a0296599f7fe21a253a58b7ac12a/src/paperqa/agents/tools.py#L328), FutureHouse, SHA c692d0d)
  against: not searched; code facts at a pinned SHA
- STORM reads one search snippet per result, capped at 1,000 words for the expert's answer: "for s in r.snippets[:1]" (SOURCED, [storm knowledge_curation.py L221](https://github.com/stanford-oval/storm/blob/fb951af7744dab086e34962e9bc6fe878e145f83/knowledge_storm/storm_wiki/modules/knowledge_curation.py#L221), Stanford OVAL, SHA fb951af; the cap is L224)
  against: not searched; code fact
- Ai2 ScholarQA extracts a verbatim quote per paper from retrieved snippets before writing: "To be clear, copy EXACT text ONLY." (SOURCED, [ai2-scholarqa-lib llms/prompts.py L7](https://github.com/allenai/ai2-scholarqa-lib/blob/19e6827ba9e7fe05068624d0851f38cd74ff5efc/api/scholarqa/llms/prompts.py#L7), Allen AI, SHA 19e6827)
  against: not searched; code fact
- deer-flow's literature-review skill (the most-starred system here) extracts from arXiv abstracts and only asks the agent to label the difference: "Distinguish abstract-based findings from full-text findings." (SOURCED, [deer-flow systematic-literature-review SKILL.md L81](https://github.com/bytedance/deer-flow/blob/22c2ca6e6f08f0882b94131eca81b376c66ee957/skills/public/systematic-literature-review/SKILL.md#L81), ByteDance, SHA 22c2ca6)
  against: not searched; one file read through `gh api`, the rest of the repo not examined
- Contrast (BELIEVED): this harness reads full text only when the researcher chooses to (24 % of newly cited papers,
  [reading-due-diligence.md](../../reading-due-diligence.md) §2.1). PaperQA2 and ScholarQA make the full-text or
  snippet read a stage the answer cannot skip, which is the structural difference; the harness instead checks
  afterwards (cite-check, auditor).

### F2. What their verification steps check

- **PaperQA2 binds citations to read chunks and strips the rest** deterministically, a check this harness makes only through cite-check fetching the link: "# strip out any leftover hallucinated citations" (SOURCED, [paper-qa types.py L510-L515](https://github.com/Future-House/paper-qa/blob/c692d0dfeac4a0296599f7fe21a253a58b7ac12a/src/paperqa/types.py#L510-L515), FutureHouse, SHA c692d0d). It never checks that a sentence is entailed by the chunk it cites (BELIEVED, from reading `Docs.aquery` in docs.py; no entailment call found).
  against: not searched; code fact
- **OpenScholar's "citation verification" adds citations after writing; it does not test existing ones.** Lines that already contain `[` are kept; only uncited lines get a citation inserted: "If any claims lack proper citations, the LM performs a post hoc insertion to ensure that citation-worthy statements are supported by passages." and "In our pipeline, we do not remove sentences that lack citation-worthy statements." (SOURCED, [OpenScholar: Synthesizing Scientific Literature with Retrieval-augmented LMs](https://arxiv.org/abs/2411.14199v1), Asai et al. 2024, arXiv v1, §2.2) `single-source`; the code condition is `if "[" in statement` (SOURCED, [OpenScholar open_scholar.py L392](https://github.com/AkariAsai/OpenScholar/blob/0e9b8fb912273d3dae39e593da86e4f6d3bf8de1/src/open_scholar.py#L392), Asai et al., SHA 0e9b8fb)
  against: "OpenScholar citation accuracy independent evaluation scholarqabench" → no independent evaluation of this step in the first 6; post-hoc citing is the pattern [reading-due-diligence.md](../../reading-due-diligence.md) §3.5 warns about (post-rationalised citations, Khan and Bhuyan 2026)
- **GPT-Researcher's fact checker never sees a source.** Its prompt gets the introduction, the researchers' section outputs and the conclusion: "Review the following draft for factual accuracy" (SOURCED, [gpt-researcher fact_checker.py L27](https://github.com/assafelovic/gpt-researcher/blob/38bfe6814ef48dd9b8787b5f851a3c18236848ef/multi_agents/agents/fact_checker.py#L27), Elovic et al., SHA 38bfe68; the draft is assembled at L13-L18), and after 3 revision rounds the run is accepted anyway: "DEFAULT_MAX_FACT_CHECK_REVISIONS = 3" (SOURCED, [gpt-researcher fact_review.py L1](https://github.com/assafelovic/gpt-researcher/blob/38bfe6814ef48dd9b8787b5f851a3c18236848ef/multi_agents/agents/fact_review.py#L1), SHA 38bfe68; force-accept at orchestrator.py L134-L135)
  against: not searched; code fact. Its eval suite does split numeric claims out, as the harness's #742 rule does: "Data claims (numbers/dates/stats) are strictly supported or unsupported — never inferred." (SOURCED, [gpt-researcher evals/quality_eval/metrics.py L478](https://github.com/assafelovic/gpt-researcher/blob/38bfe6814ef48dd9b8787b5f851a3c18236848ef/evals/quality_eval/metrics.py#L478), SHA 38bfe68)
- **STORM has no verification step**; its prompts say "do not hallucinate" (knowledge_curation.py L176) and a
  post-processor only trims unfinished sentences (L232) (BELIEVED, from a grep for verify, entail, support and
  hallucinat over `knowledge_storm/`).
- **Ai2 ScholarQA aligns each quote back to the source** by exact match, then letters-only match, then a word-overlap ratio of at least 0.75, and records section title and offsets: "# Method 1: Exact string matching (high precision)" (SOURCED, [ai2-scholarqa-lib scholar_qa.py L274](https://github.com/allenai/ai2-scholarqa-lib/blob/19e6827ba9e7fe05068624d0851f38cd74ff5efc/api/scholarqa/scholar_qa.py#L274), Allen AI, SHA 19e6827; methods 2 and 3 at L278 and L282). A quote that matches nothing is kept, without a section (L323-L330) (BELIEVED, from reading the loop). This is the nearest thing to cite-check in the five systems, and it is looser: a near-match passes and a miss is not dropped.
  against: not searched; code fact
- **Contradiction search as a pipeline (ContraCrow)**: PaperQA2 run per extracted claim with a contradiction prompt and an 11-point scale; on ContraDetect, AUC 0.842 and, at threshold 8, 73 % accuracy, 88 % precision, 7 % false positives; 98 % "lack of evidence" on 42 claims nobody had reported on (§5). On 93 papers it flagged 2.34 contradictions a paper, 70 % of which experts upheld, so 1.64 (VERIFIED arithmetic, [r3_numbers.py](scripts/r3_numbers.py)). A blind check found the anchoring the harness's blind reader guards against: experts who saw the model's reasoning agreed 70 %, experts without it agreed 60.42 % against 75.5 % with each other, "indicating that humans are significantly more correlated with each other than they are with ContraCrow" (SOURCED, [Language agents achieve superhuman synthesis of scientific knowledge](https://arxiv.org/abs/2409.13740v2), Skarlinski et al. 2024, arXiv v2, §5) `single-source`
  against: "deep research agent fact-checking loop self-verification report claims" → no replication of ContraCrow found; the authors note the annotator concern themselves: they "might exhibit some bias toward agreeing with the model" (same §5)

### F3. Their measured results next to this harness's

The tasks differ, so no row is comparable with another (BELIEVED). Each row is the system's best reported figure on its
own task, with who judged it.

| System | What was measured | Judge | Result | Source |
|---|---|---|---|---|
| PaperQA2 (WikiCrow) | cited and unsupported statements in generated gene articles, 375 statements | blinded human experts | 13.5 % vs 24.9 % for Wikipedia; uncited 3.5 % vs 13.6 % | §4 |
| PaperQA2 (LitQA2) | precision / accuracy on 248 body-only questions, abstaining 21.9 % | key | 85.2 % / 66.0 % (n = 3 runs) | §2 |
| STORM | sentences supported by their citations | Mistral 7B judge | 84.83 % | §5.1 Table 4 |
| OpenScholar-8B / -GPT4o | citation F1 on Scholar-CS | AttrScore FLAN-T5-XL judge | 47.9 / 39.5 | §4.3 |
| ContraCrow | contradiction detection on ContraDetect | key | AUC 0.842; 88 % precision, 7 % FPR at threshold 8 | §5 |
| BibAgent (Claude Opus 4) | miscitation label and reason, pass@3, 6,350 synthetic miscitations | GPT-4o grader with gold reason | 100.0 (full-text baseline 94.3) | §4.4 Table 1 |
| GPT-Researcher | binary hallucination check, checked-in result | GPT-4o judge | 1 of 2 queries | repo `evals/hallucination_eval/results` |
| this harness's auditor | planted errors caught at Blocking / false alarms on controls, 2 notes | planted key | 17/18 (Wilson [74, 99]); 0/24 ([0, 14]) | [reading-due-diligence.md](../../reading-due-diligence.md) §4.3.1 |

- WikiCrow's gain over Wikipedia is reasoning, not attribution: "suggesting that the improved factuality of WikiCrow over Wikipedia was largely due to improvements in reasoning" with "only 3.5% of WikiCrow statements were uncited, vs. 13.6% for Wikipedia" (SOURCED, [Language agents achieve superhuman synthesis of scientific knowledge](https://arxiv.org/abs/2409.13740v2), Skarlinski et al. 2024, arXiv v2, §4) `single-source`. Precision recomputed from the shares is 86.0 % and 71.2 % against the reported 86.1 % and 71.2 % (VERIFIED, [r3_numbers.py](scripts/r3_numbers.py))
  against: "PaperQA2 LitQA2 replication independent evaluation" → none found; one expert grading round
- STORM's errors are the harness's F10-F12 kind (a real source used for what it does not say), not inventions. The judge found about 15 % of sentences unsupported (84.83 % supported, §5.1 Table 4), and an author's review of 10 articles found that "the most common errors stem from the tendency of LLMs to form improper inferential links between different pieces of information presented in the context window" (SOURCED, [Assisting in Writing Wikipedia-like Articles From Scratch with Large Language Models](https://arxiv.org/abs/2402.14207v2), Shao et al. 2024, arXiv v2, Appendix C.3) `single-source`
  against: "deep research agent citation errors single document summarization multi-document synthesis" → Hirsch et al. 2026 (found by this search for [reading-due-diligence.md](../../reading-due-diligence.md) §3.1) report the same split: single-document agents err least
- OpenScholar's citation score is itself an LLM judge's: "which is FLAN-T5-XL trained on a mixture of attribution tasks", sentences scored after "compute citation precision and recall at the sentence level" (SOURCED, [OpenScholar: Synthesizing Scientific Literature with Retrieval-augmented LMs](https://arxiv.org/abs/2411.14199v1), Asai et al. 2024, arXiv v1, Appendix B.3.3) `single-source`
  against: "LLM attribution verifier agreement with human labels citation support" → Goo et al. 2026 (found by this search for [reading-due-diligence.md](../../reading-due-diligence.md) §3.3) show that the same outputs score 3-18 % unsupported depending on the verifier, and they use this AttrScore model as one of them
- **Their own ablation says the post-hoc citation step helps, the self-feedback loop is mixed.** Removing attribution cost 3.9 (8B) and 8.9 (GPT-4o) citation F1; removing feedback cost GPT-4o 8.5 but raised the 8B's citation F1 by 2.3; removing the reranker cost 19.7 and 16.6 (VERIFIED arithmetic on the LaTeX table, [r3_numbers.py](scripts/r3_numbers.py)). The authors: "the removal of post-hoc attribution assessments negatively affected both citation accuracy and final output correctness" and feedback "gives limited performance drops in our trained 8B" (SOURCED, [OpenScholar: Synthesizing Scientific Literature with Retrieval-augmented LMs](https://arxiv.org/abs/2411.14199v1), Asai et al. 2024, arXiv v1, §4.3) `single-source`
  against: "OpenScholar citation accuracy independent evaluation scholarqabench" → none found; single runs, no intervals, an LLM judge; a post-hoc citation raises a citation score by construction, so the gain is not evidence of support
- **On the same retrieved context, the more agentic pipeline gets flagged more.** Pooled over four open 27-35B models, at a 90 % guaranteed catch rate: "the flag rate at the high-recall operating point is about 3% for OpenScholar and 6% for PaperQA2, against about 2.5% for the bare model" (SOURCED, [Evaluating and Guarding Citation Faithfulness in Agentic Scientific Synthesis](https://arxiv.org/abs/2607.20527v1), Goo et al. 2026, arXiv v1, §5.5, Table 3: n = 250 citations a cell) `single-source`
  against: "OpenScholar citation accuracy independent evaluation scholarqabench" → no other reproduction of both pipelines; these are flag rates (review budget), not error rates, and the generators are open models, not the published ones
- **A per-claim retrieval funnel beats reading the whole cited paper**, on BibAgent's own benchmark: "consistently improves Acc-pass@3 over the corresponding Full-Text baseline while substantially reducing computation", with 44.6-79.4 % fewer tokens (SOURCED, [BibAgent: An Agentic Framework for Traceable Miscitation Detection in Scientific Literature](https://arxiv.org/abs/2601.16993v2), Li et al. 2026, arXiv v2, §4.4) `single-source`. The text says gains of +5.7 to +19.8; its Table 1 gives +2.1 (gemini-2.5-pro) to +25.9 (Ministral 3 14B) over 23 backbones, so the table is taken (VERIFIED, [r3_numbers.py](scripts/r3_numbers.py)). The metric is lenient, since "an instance contributes 1 to the numerator if at least one of the three sampled predictions is graded as fully correct" (SOURCED, same paper, Appendix E.1), every instance is a synthetic miscitation (§2.2), and no false-alarm rate on correct citations is reported (BELIEVED: searches of the text for "false positive" and "correctly cited" found only the ethics paragraph)
  against: "miscitation detection agent scientific literature full text" → FalsiCite (SSRN 2026) and a WWW 2026 graph method, neither read; no replication of BibAgent's numbers
- **Giving the synthesiser single-document extracts instead of multi-document notes** raised AI-Q's citation precision 87.6 → 94.1 and recall 64.5 → 69.7 (Table 3, ± SE); a prompt line "do NOT use information which is not backed by citations" did about as well on recall: "both interventions substantially increase citation recall by 5% without significantly changing output quality" (SOURCED, [Who is the Agent to Blame? Localizing Faithfulness and Citation Mistakes in Agentic Deep Research](https://arxiv.org/abs/2608.24306v1), Hirsch et al. 2026, arXiv v1, §7) `single-source`. Treating arms as independent, the recall gains are z = 0.92 and 1.01 and the snippet arm's precision gain z = 1.80, so none clears 1.96 (VERIFIED, [r3_numbers.py](scripts/r3_numbers.py)); 20 DeepResearch Bench tasks
  against: "deep research agent claim verification loop ablation unsupported claims reduced" → no replication; one system (AI-Q)

### F4. What this harness does that none of the five does (BELIEVED, from the code read)

- A deterministic gate that a SOURCED claim's quote occurs in the fetched full text (cite-check). ScholarQA aligns quotes
  but keeps the unaligned ones (F2); PaperQA2 checks only that a citation key was read.
- A measured verifier with planted errors and clean controls (17/18 at Blocking, 0/24 false alarms). Of the systems
  read, only ContraCrow reports a false-positive rate; BibAgent and the repos' evals report none.
- A counter-evidence line per claim (`against:`). ContraCrow does this as a full pipeline; the harness's version reads
  search titles and abstracts only.
- arXiv version pinning, and labels that separate a fetched quote from a judgement.

## Mechanisms this harness lacks

| # | Mechanism | Seen in | Evidence of effect | Label |
|---|---|---|---|---|
| M1 | A known-answer set whose answers are in the body, not the abstract, scored as precision and accuracy with an explicit "insufficient information" option | PaperQA2 LitQA2 (§2) | It discriminated their design choices (agent vs fixed pipeline p = 0.015, RCS p < 0.001, n = 3 runs); `dev eval research` has no baseline yet and its questions do not exclude abstract answers ([research-eval.md](../../research-eval.md) §0) | SOURCED for LitQA2; transfer ASSUMED |
| M2 | Before judging, retrieve the passages of the cited paper closest to the claim (embed, rerank, NLI windows), escalate only the unclear ones | BibAgent ACSV (§3.2) | +2.1 to +25.9 pass@3 over whole-paper reading, 44.6-79.4 % fewer tokens; lenient metric, synthetic errors, no false-alarm rate. Would address the harness's "claim held after one section" miss (§4.3) | SOURCED, `single-source`; transfer ASSUMED |
| M3 | Self-consistency on the verifier: M samples, majority verdict, "Undecidable" with evidence windows below 0.6 agreement | BibAgent (§3.2) | no ablation isolating it found; reruns err in different places ([reading-due-diligence.md](../../reading-due-diligence.md) §3.4) argues for it; cost × M | ASSUMED |
| M4 | A calibrated entailment flagger that picks which claims the auditor reads first, with a declared review budget | Goo et al. 2026 (§5.5) | about 3-6 flagged citations per 100 at a 90 % guaranteed catch on deployed outputs; a triage, not a gate | SOURCED, `single-source` |
| M5 | Per-claim contradiction search through full text, not titles | ContraCrow (§5) | AUC 0.842, FPR 7 % at threshold 8 on ContraDetect; no comparison with a title-level search exists | SOURCED for ContraCrow; gain over `against:` ASSUMED |
| M6 | Citation keys that only resolve to passages read in the run, others stripped | PaperQA2 types.py L510-L515 | none measured for PaperQA2; equals read receipts (#729), which the harness already ranks last | BELIEVED low value |

Not worth adopting (BELIEVED): OpenScholar's post-hoc citation insertion (raises a citation score by construction, and
is the post-rationalisation pattern); GPT-Researcher's source-blind fact checker with forced acceptance; summarising
sections with a cheaper model before the researcher reads (PaperQA2 found weak summarisers lower accuracy below no
summariser at all, §3).

## Open gaps

- No system read reports a verifier's catch rate on natural (not synthetic) miscitations in research notes; the
  harness's 17/18 is on 2 notes and planted errors. A larger planted set, or the backfill's real errors, is the test.
- M2's gain is from one paper with a lenient metric; a pilot on the harness's planted-error notes (auditor with and
  without a claim-to-passage locator) would measure it directly.
- Ai2 ScholarQA's paper (arXiv 2504.10861) and its citation numbers were not read; deer-flow beyond one skill,
  open_deep_research, Tongyi DeepResearch and MiroThinker were not examined.

## Scripts

Arithmetic: [r3_numbers.py](scripts/r3_numbers.py) (moved here by the #837 synthesis; output in [r3_numbers_out.txt](scripts/r3_numbers_out.txt));
its output, verbatim: harness 17/18 Wilson (74, 99), 0/24 (0, 14); PaperQA2 85.2 × (1 − 0.219) = 66.5 vs reported
66.0; WikiCrow precision 86.0 vs 86.1, Wikipedia 71.2 vs 71.2; ContraCrow 2.34 × 0.70 = 1.64; AI-Q snippets recall
+5.2 (SE 5.66, z 0.92), precision +6.5 (SE 3.61, z 1.80), guidance recall +5.1 (z 1.01), precision +3.4 (z 0.90);
OpenScholar deltas as in F3; BibAgent gains min +2.1, max +25.9, n = 23, three above 19.8.

## Sources

- [Language agents achieve superhuman synthesis of scientific knowledge](https://arxiv.org/abs/2409.13740v2), Skarlinski et al. 2024, arXiv v2
- [OpenScholar: Synthesizing Scientific Literature with Retrieval-augmented LMs](https://arxiv.org/abs/2411.14199v1), Asai et al. 2024, arXiv v1
- [Assisting in Writing Wikipedia-like Articles From Scratch with Large Language Models](https://arxiv.org/abs/2402.14207v2), Shao et al. 2024, arXiv v2
- [BibAgent: An Agentic Framework for Traceable Miscitation Detection in Scientific Literature](https://arxiv.org/abs/2601.16993v2), Li et al. 2026, arXiv v2
- [Who is the Agent to Blame? Localizing Faithfulness and Citation Mistakes in Agentic Deep Research](https://arxiv.org/abs/2608.24306v1), Hirsch et al. 2026, arXiv v1
- [Evaluating and Guarding Citation Faithfulness in Agentic Scientific Synthesis](https://arxiv.org/abs/2607.20527v1), Goo et al. 2026, arXiv v1
- [From Fluent to Verifiable: Claim-Level Auditability for Deep Research Agents](https://arxiv.org/abs/2602.13855v1), Rasheed et al. 2026, arXiv v1: a perspective proposing provenance coverage, soundness, contradiction transparency and audit effort as metrics; `abstract-only`, no number taken
- Repositories at the SHAs in the first table: paper-qa, OpenScholar, storm, gpt-researcher, ai2-scholarqa-lib, deer-flow
