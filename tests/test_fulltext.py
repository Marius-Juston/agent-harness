"""#512: full texts as sections, verbatim quote matching, and cite-check's quote rules. Fixture papers, no network."""

import json
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from devkit import citecheck, cli, fulltext, lit

PAPERS = Path(__file__).parent / "fixtures" / "papers"


def html() -> fulltext.FullText:
    return fulltext.from_markup((PAPERS / "latexml.html").read_text(), "https://arxiv.org/html/2607.00001")


def pdf_bytes(lines: list[str]) -> bytes:
    """A one-page PDF whose text layer holds `lines`, one per text line (enough for pypdf to extract)."""
    esc = [ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for ln in lines]
    stream = "BT /F1 9 Tf 12 TL 40 800 Td " + " ".join(f"({x}) Tj T*" for x in esc) + " ET"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    return out + f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()


PDF_LINES = [
    "Alarm Fatigue Revisited",
    "Abstract",
    "Operators stop trusting automation that raises false alarms.",
    "1 Introduction",
    "Automation that cries wolf is switched off by the people it",
    "should help, a pattern seen across many control rooms.",
    "2 Results",
    "Operators ignored 41 of 60 alarms once the false-alarm rate was high, an evalu-",
    "ation repeated in three plants.",
    "References",
    "B. Author. 2020.",
]


# ---- sections ----


def test_latexml_html_becomes_an_outline_without_navigation_or_scripts():
    ft = html()
    heads = [h for h, _ in ft.sections]
    assert heads[:3] == ["Verifier Strictness and Citation Faithfulness", "Abstract", "1 Introduction"]
    assert "3.2 Results" in heads and "Agreement." in heads and "Appendix A Prompts" in heads
    assert "Report issue" not in ft.whole() and "never text" not in ft.whole() and "LaTeXML" not in ft.whole()
    assert "x-tex" not in ft.whole() and "Abstract (" in ft.outline()


@pytest.mark.parametrize(
    ("locator", "head", "has", "lacks"),
    [
        ("abstract", "Abstract", "strictness of an automated verifier", "Agentic systems read"),
        ("§3.2", "3.2 Results", "0.27 to 0.30", "six verifiers"),  # an unnumbered paragraph heading stays inside
        ("Section 3", "3 Method", "six verifiers", "English computer-science"),  # 3 holds 3.1 and 3.2, not 4
        ("§Limitations", "4 Limitations", "English", "References"),
        ("Appendix A", "Appendix A Prompts", "yes or no", "Limitations"),
    ],
)
def test_a_locator_finds_its_section_and_subsections_only(locator, head, has, lacks):
    found = html().locate(locator)
    assert found is not None and found[0] == head
    assert has in found[1] and lacks not in found[1]


@pytest.mark.parametrize("locator", ["Table 2", "Fig. 3", "p. 7", "§9.9", "§Nonexistent"])
def test_captions_pages_and_missing_sections_are_not_located(locator):
    assert html().locate(locator) is None


def test_jats_titles_inside_sections_are_headings_but_table_captions_are_not():
    ft = fulltext.from_markup((PAPERS / "jats.xml").read_text(), "https://www.ebi.ac.uk/x", "xml")
    heads = [h for h, _ in ft.sections]
    assert heads[1:] == ["Abstract", "Introduction", "Results", "Subgroups", "Discussion", "References"]
    results = ft.locate("Results")
    assert results and "41 of 60" in results[1] and "Table 1. Alarm responses" in results[1]


def test_pdf_sections_and_a_quote_across_a_hyphenated_line_break():
    ft = fulltext.from_pdf(pdf_bytes(PDF_LINES), "https://example.org/a.pdf")
    assert ft is not None and ft.kind == "pdf"
    assert [h for h, _ in ft.sections][1:] == ["Abstract", "1 Introduction", "2 Results", "References"]
    results = ft.locate("§2")
    assert results and fulltext.contains(results[1], "an evaluation repeated in three plants")


def test_a_broken_pdf_is_unreadable_not_a_crash():
    assert fulltext.from_pdf(b"%PDF-1.4 garbage", "https://example.org/b.pdf") is None


# ---- verbatim matching ----


def test_normalising_forgives_layout_not_wording():
    text = "the veriﬁer’s strictness—only the evalu-\n  ation"  # ligature, curly apostrophe, em dash, hyphen break
    assert fulltext.contains(text, "the verifier's strictness-only the evaluation")
    assert fulltext.contains(text, "THE VERIFIER'S   strictness")
    assert not fulltext.contains(text, "the verifier's leniency")


def test_ellipses_and_insertions_split_a_quote_into_ordered_pieces():
    text = "Disuse of automation is commonly caused by alarms that activate falsely, the study found in 2019."
    assert fulltext.contains(text, "Disuse of automation is … alarms that activate falsely")
    assert fulltext.contains(text, "[it] is commonly caused by ... alarms that activate falsely")
    assert not fulltext.contains(text, "alarms that activate falsely ... Disuse of automation is")  # out of order


def test_digits_keep_their_hyphens_and_spaces():
    """#584 review B2: '3-5%' must not match '35%', nor '3 5' match '35'."""
    text = "We ran it. Accuracy improves by 3-5% across tasks, then by 1 2 points."
    assert not fulltext.contains(text, "improves by 35% across")
    assert not fulltext.contains(text, "then by 12 points")
    assert fulltext.contains(text, "improves by 3–5 % across")  # an en dash and a space are layout


@pytest.mark.parametrize(
    ("quote", "why"),
    [
        ("the results", "under 3 words"),
        ("[our approach clearly dominates all baselines] the", "under 3 words"),  # the insertion is not the source's
        ("We ... improves ... across", "4 words in each fragment"),
        ("Accuracy improves by 3-5% ... then", "4 words in each fragment"),
    ],
)
def test_a_quote_too_short_to_prove_anything_never_matches(quote, why):
    """#584 review B2: each of these matched any text holding its words."""
    text = "We ran it. Accuracy improves by 3-5% across tasks, then by 1 2 points. The results hold."
    assert why in fulltext.too_short(quote)
    assert not fulltext.contains(text, quote)


@settings(max_examples=200, deadline=None)
@given(
    words=st.lists(st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=9), min_size=3),
    data=st.data(),
)
def test_any_span_of_the_text_matches_under_any_reflow(words, data):
    lo = data.draw(st.integers(0, len(words) - 3))
    hi = data.draw(st.integers(lo + 3, len(words)))
    seps = data.draw(st.lists(st.sampled_from([" ", "\n", "  ", " \n "]), min_size=len(words), max_size=len(words)))
    text = "".join(w + s for w, s in zip(words, seps, strict=True))
    assert fulltext.contains(text, " ".join(words[lo:hi]))


# ---- claims in a note ----

NOTE = """# Research: x

- Verifier strictness alone moved the rate: "ranged from 3 % to 18 % depending only on the verifier's strictness"
  (SOURCED, Goo et al. 2026, [Evaluating Citation Faithfulness](https://arxiv.org/abs/2607.00001), arXiv, §3.2).
- Alarm fatigue (SOURCED, [Humans and Automation](https://doi.org/10.1518/0018720977(83)), Human Factors 1997,
  abstract: "disuse … is commonly caused by alarms that activate falsely"; BELIEVED, [Other](https://arxiv.org/abs/2601.00002)).
- A side remark (BELIEVED, [Not checked](https://arxiv.org/abs/2601.00003)).
- No quote here (SOURCED, [Some paper](https://arxiv.org/abs/2601.00004), Table 2, `single-source`).
- Docs are not papers (SOURCED, [Claude Code docs](https://code.claude.com/docs/en/sub-agents)).
"""


def test_claims_find_each_sourced_paper_with_its_own_quote_locator_and_tags(tmp_path):
    found = citecheck.claims(tmp_path / "n.md", NOTE)
    by = {c.ident: c for c in found}
    assert set(by) == {"2607.00001", "10.1518/0018720977(83)", "2601.00004"}  # BELIEVED and docs links are skipped
    goo = by["2607.00001"]
    assert goo.locator == "§3.2" and goo.quote.startswith("ranged from 3 %") and goo.line == 3
    alarm = by["10.1518/0018720977(83)"]
    assert alarm.locator == "abstract" and alarm.quote.startswith("disuse")
    bare = by["2601.00004"]
    assert bare.quote == "" and bare.locator == "Table 2" and bare.tags == {"single-source"}


# ---- the rules ----


def claim(quote: str, locator: str, tags: tuple[str, ...] = ()) -> citecheck.Claim:
    return citecheck.Claim(
        Path("note.md"), 3, "https://arxiv.org/abs/2607.00001", "2607.00001", locator, quote, quote, frozenset(tags)
    )


def run(c: citecheck.Claim, ft=None, why="no open-access copy", lenient=False):
    texts = (lambda _id: (ft, why)) if not isinstance(ft, Exception) else _raiser(ft)
    return citecheck.check_quotes([c], texts, lenient)


def _raiser(exc):
    def texts(_id):
        raise exc

    return texts


def test_a_quote_in_its_cited_section_passes_and_counts_as_read_in_full():
    problems, notes, counts = run(claim("ranged from 3 % to 18 % depending only on", "§3.2"), html())
    assert problems == [] and notes == []
    assert counts["note.md"] == {"claims": 1, "quoted": 1, "quotes": 1, "abstract-only": 0, "in full text": 1}


def test_a_quote_absent_from_the_paper_fails():
    problems, _, _ = run(claim("ranged from 1 % to 90 % regardless of the verifier", "§3.2"), html())
    assert len(problems) == 1 and "quote not found in the full text" in problems[0]


def test_a_quote_from_another_section_fails_for_html_and_is_a_note_for_pdf():
    problems, _, _ = run(claim("We compare six verifiers", "§4"), html())
    assert len(problems) == 1 and "not in '4 Limitations'" in problems[0]
    ft = fulltext.from_pdf(pdf_bytes(PDF_LINES), "https://example.org/a.pdf")
    problems, notes, _ = run(claim("Automation that cries wolf is switched off", "§2"), ft)
    assert problems == [] and "approximate" in notes[0]


def test_a_table_locator_is_checked_against_the_whole_text():
    problems, notes, _ = run(claim("Negative-specific agreement between verifiers", "Table 3"), html())
    assert problems == [] and notes == []


@pytest.mark.parametrize(
    ("quote", "kind"),
    [
        ("unsupported-citation rate ranged from 3 % to 18 %", "numeric"),
        ("We study how the strictness of an automated verifier changes", "method"),
        ("Verifiers disagree on which citations to flag", ""),
    ],
)
def test_the_abstract_cannot_back_a_numeric_method_or_limitation_claim_when_the_paper_is_reachable(quote, kind):
    c = claim(quote, "abstract")
    assert c.kind() == kind
    problems, _, counts = run(c, html())
    if kind:
        assert len(problems) == 1 and f"a {kind} claim rests on the abstract" in problems[0]
    else:
        assert problems == []  # a framing claim the abstract states is fine
    assert counts["note.md"]["abstract-only"] == 1


def test_a_limitation_claim_on_the_abstract_fails_too():
    assert claim("results hold only for English papers", "abstract").kind() == "limitation"


def test_no_reachable_full_text_needs_the_abstract_only_tag():
    problems, _, counts = run(claim("disuse is commonly caused by false alarms", "abstract"))
    assert len(problems) == 1 and "tag the claim `abstract-only`" in problems[0]
    problems, _, counts = run(claim("disuse is commonly caused by false alarms", "abstract", ("abstract-only",)))
    assert problems == [] and counts["note.md"]["abstract-only"] == 1


def test_an_abstract_only_tag_does_not_excuse_skipping_a_reachable_paper():
    problems, _, _ = run(claim("ranged from 3 % to 18 %", "", ("abstract-only",)), html())
    assert len(problems) == 1 and "numeric claim rests on the abstract" in problems[0]


def test_a_missing_quote_or_locator_fails():
    c = claim("", "§3.2")
    problems, _, counts = run(c, html())
    assert "no verbatim quote" in problems[0] and counts["note.md"]["quoted"] == 0
    problems, _, _ = run(claim("ranged from 3 % to 18 %", ""), html())
    assert "no locator" in problems[0]


def test_an_unreachable_source_is_a_problem_or_a_note_when_lenient():
    c = claim("ranged from 3 % to 18 %", "§3.2")
    problems, _, counts = run(c, lit.SourceError("arxiv: HTTP 503 after 2 tries"))
    assert "not reachable now" in problems[0] and counts["note.md"]["abstract-only"] == 0
    problems, notes, _ = run(c, lit.SourceError("arxiv: HTTP 503 after 2 tries"), lenient=True)
    assert problems == [] and "not reachable now" in notes[0]


def test_each_source_is_read_once_per_run():
    calls = []

    def texts(ident):
        calls.append(ident)
        return html(), ""

    citecheck.check_quotes([claim("six verifiers", "§3.1"), claim("0.27 to 0.30", "§3.2")], texts)
    assert calls == ["2607.00001"]


def test_cite_check_reports_quote_problems_and_counts_per_note(tmp_path, monkeypatch):
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    crossref = json.dumps({"message": {"title": ["Humans and Automation"]}})
    monkeypatch.setattr(citecheck, "_get", lambda url, timeout=20: (200, {}, crossref if "crossref" in url else ""))
    monkeypatch.setattr(
        citecheck, "arxiv_entries", lambda ids: dict.fromkeys(ids, ("Evaluating Citation Faithfulness", 1))
    )
    note = tmp_path / "n.md"
    note.write_text(NOTE)
    _, problems, notes = citecheck.check_notes([note], texts=lambda ident: (html(), ""))
    assert any("2601.00004" in p and "no verbatim quote" in p for p in problems)
    assert any("1518" in p and "too short" in p for p in problems)  # "disuse …": a one-word fragment
    assert "n.md: 3 claims, 2 quoted, 2 quotes, 1 abstract-only, 1 in full text (SOURCED paper claims)" in notes


# ---- fetching and caching ----


class Net:
    def __init__(self, answers: dict[str, tuple[int, bytes]]):
        self.answers, self.calls = answers, []

    def __call__(self, url, headers):
        self.calls.append(url)
        status, body = self.answers.get(url, (404, b""))
        return status, {}, body


def client(tmp_path, net: Net, get=None) -> lit.Client:
    clock = [1_000_000.0]
    return lit.Client(
        tmp_path,
        get=get or (lambda url, headers: (404, {}, "")),
        get_bytes=net,
        clock=lambda: clock[0],
        sleep=lambda s: clock.__setitem__(0, clock[0] + s),
        env={},
    )


def long_html() -> bytes:
    filler = "<p>" + "padding words for a full paper " * 250 + "</p>"
    return (PAPERS / "latexml.html").read_text().replace("</article>", filler + "</article>").encode()


def test_arxiv_html_is_read_once_then_served_from_the_cache(tmp_path):
    net = Net({"https://arxiv.org/html/2607.00001": (200, long_html())})
    ft, why = client(tmp_path, net).full_text("2607.00001")
    assert ft and why == "" and ft.locate("3.2")
    again, _ = client(tmp_path, Net({})).full_text("arXiv:2607.00001")  # another worktree, the id's other spelling
    assert again and again.sections == ft.sections and net.calls == ["https://arxiv.org/html/2607.00001"]


def test_without_arxiv_html_the_pdf_is_read(tmp_path):
    body = pdf_bytes(PDF_LINES * 40)
    net = Net({"https://arxiv.org/pdf/2607.00001": (200, body)})
    ft, _ = client(tmp_path, net).full_text("2607.00001")
    assert ft and ft.kind == "pdf"
    assert net.calls == ["https://arxiv.org/html/2607.00001", "https://arxiv.org/pdf/2607.00001"]


def test_an_abstract_page_is_not_a_full_text_and_none_is_cached(tmp_path):
    net = Net({"https://arxiv.org/html/2607.00001": (200, (PAPERS / "latexml.html").read_bytes())})
    ft, why = client(tmp_path, net).full_text("2607.00001")
    assert ft is None and "not a full paper" in why and "HTTP 404" in why
    assert client(tmp_path, Net({})).full_text("2607.00001") == (None, why)  # cached: no second fetch


def test_a_transient_answer_raises_and_is_not_cached(tmp_path):
    net = Net({"https://arxiv.org/html/2607.00001": (503, b"")})
    with pytest.raises(lit.SourceError, match="503 after 2 tries"):
        client(tmp_path, net).full_text("2607.00001")
    assert len(net.calls) == 2 and not list((tmp_path / "fulltext").glob("*.json"))


def test_a_doi_reads_europe_pmc_xml_for_a_pmc_copy(tmp_path):
    record = {"results": [{"id": "https://openalex.org/W1", "doi": "https://doi.org/10.1000/x",
                           "title": "Alarm Fatigue in Automated Monitoring",
                           "best_oa_location": {"pdf_url": "https://europepmc.org/article/PMC/PMC123"},
                           "abstract_inverted_index": {"Alarms.": [0]}}]}  # fmt: skip

    def get(url, headers):
        return (200, {}, json.dumps(record)) if "openalex" in url else (404, {}, "")

    xml = (PAPERS / "jats.xml").read_text().replace("</body>", "<p>" + "word " * 1000 + "</p></body>")
    pmc = "https://www.ebi.ac.uk/europepmc/webservices/rest/PMC123/fullTextXML"
    net = Net({pmc: (200, xml.encode())})
    ft, _ = client(tmp_path, net, get).full_text("10.1000/x")
    assert ft and ft.kind == "xml" and net.calls == [pmc] and ft.locate("Results")


def test_a_doi_without_an_open_access_copy_has_no_full_text(tmp_path):
    record = {"results": [{"id": "https://openalex.org/W1", "doi": "https://doi.org/10.1000/y", "title": "Closed",
                           "abstract_inverted_index": {"Closed.": [0]}}]}  # fmt: skip
    ft, why = client(tmp_path, Net({}), lambda u, h: (200, {}, json.dumps(record))).full_text("10.1000/y")
    assert ft is None and why == "no open-access copy"


def test_lit_read_prints_the_outline_or_one_section(tmp_path):
    c = client(tmp_path, Net({"https://arxiv.org/html/2607.00001": (200, long_html())}))
    code, out = lit.read(c, "2607.00001")
    assert code == 0 and "3.2 Results (" in out and "0.27" not in out  # the outline only, never the text
    code, out = lit.read(c, "2607.00001", "3.2")
    assert code == 0 and "0.27 to 0.30" in out and "six verifiers" not in out
    code, out = lit.read(c, "2607.00001", "9")
    assert code == 1 and "not in the outline" in out
    assert lit.read(client(tmp_path / "x", Net({})), "2601.00009")[0] == 1  # no full text anywhere


def test_lit_read_is_a_subcommand():
    a = cli.build().parse_args(["lit", "read", "10.1000/x", "--section", "Appendix B"])
    assert (a.sub, a.id, a.section) == ("read", "10.1000/x", "Appendix B")


# ---- regressions found running cite-check over docs/research (#512) ----


def test_latexml_zero_width_spaces_do_not_break_a_quote():
    """harness-efficiency.md:155: arXiv HTML renders `KN` as `K​N`."""
    assert fulltext.contains("a pooled standard error across all K​N answers", "across all KN answers")


def test_a_quote_before_an_earlier_citation_belongs_to_that_citation(tmp_path):
    """software-discovery.md:277: the uv docs' quote was checked against the Guo paper cited after it."""
    text = (
        '- `--no-build`: "operations that require building a source distribution will exit with an error" '
        "([uv settings](https://docs.astral.sh/uv/reference/settings/), SOURCED). That matters because 74.81% of "
        "files reached users through source installation ([Guo 2023](https://doi.org/10.1109/ase.2023.1), abstract, "
        "SOURCED).\n"
    )
    [guo] = citecheck.claims(tmp_path / "n.md", text)
    assert guo.quote == "" and guo.locator == "abstract"


def test_each_table_row_is_its_own_claim(tmp_path):
    """harness-efficiency.md:134: words quoted in one table row were charged to a paper cited in another."""
    text = (
        '| 1 | "reconsider the approach" after round 3 | BELIEVED |\n'
        "| 2 | a row with a paper | SOURCED, [P](https://arxiv.org/abs/2609.00001), §2 |\n"
    )
    [row] = citecheck.claims(tmp_path / "n.md", text)
    assert row.quote == "" and row.line == 2


# ---- review round 1 on #584 ----


def test_an_unnumbered_section_holds_its_nested_subsections():
    """B1: a JATS <sec> inside Results, and an HTML h3 under an h2, belong to the section a locator names."""
    ft = fulltext.from_markup((PAPERS / "jats.xml").read_text(), "u", "xml")
    results = ft.locate("Results")
    assert results and fulltext.contains(results[1], "Experienced operators ignored more alarms")
    assert "Designers should keep" not in results[1]  # the next sibling <sec> ends it
    page = "<h2>Results</h2><p>alpha beta gamma.</p><h3>Subgroups</h3><p>delta epsilon zeta eta.</p><h2>Discussion</h2>"
    flat = fulltext.from_markup(page, "u").locate("§Results")
    assert flat and "delta epsilon" in flat[1] and "Discussion" not in flat[1]


@pytest.mark.parametrize(
    ("text", "locators"),
    [
        ("see §4 for details; §3.2 shows", ["§4", "§3.2"]),
        ("(§3.1 Resampling and §4.2 Paired analysis)", ["§3.1", "§4.2"]),  # harness-efficiency.md:155
        ("§Related Work and more", ["§Related Work"]),
    ],
)
def test_a_locator_takes_no_lowercase_words_after_it(text, locators):
    """B3: under re.I, `[A-Z][a-z]+` took 'for details' and 'Resampling and' into the locator."""
    assert fulltext.LOCATOR.findall(text) == locators


def test_a_locator_missing_from_an_html_paper_fails_and_from_a_pdf_is_a_note():
    """B3: a made-up §9 used to fall back to a whole-text match with only a note."""
    problems, _, _ = run(claim("On identical agent outputs the unsupported-citation rate", "§9"), html())
    assert len(problems) == 1 and "'§9' is not in the outline" in problems[0]
    ft = fulltext.from_pdf(pdf_bytes(PDF_LINES), "https://example.org/a.pdf")
    problems, notes, _ = run(claim("Automation that cries wolf is switched off", "§9"), ft)
    assert problems == [] and "PDF headings are approximate" in notes[0]


def test_an_oversized_or_slow_pdf_is_no_full_text():
    """B4: a PDF is untrusted input: refused over PDF_MAX_BYTES, and a parse past its time limit is killed."""
    assert fulltext.from_pdf(b"%PDF" + b"0" * fulltext.PDF_MAX_BYTES, "u") is None
    assert fulltext.from_pdf(pdf_bytes(PDF_LINES), "u", seconds=0.001) is None
    assert fulltext.from_pdf(pdf_bytes(PDF_LINES), "u") is not None


def test_permanent_failures_are_cached_as_no_full_text(tmp_path):
    """Nit: a DOI no source knows, and an OA link that is not http(s), are definite answers, not transient ones."""
    unknown = client(tmp_path, Net({}), lambda u, h: (200, {}, json.dumps({"results": []})))
    assert unknown.full_text("10.1000/nobody") == (None, "no record for 10.1000/nobody")
    record = {"results": [{"id": "https://openalex.org/W1", "doi": "https://doi.org/10.1000/z", "title": "Z",
                           "best_oa_location": {"pdf_url": "ftp://example.org/z.pdf"},
                           "abstract_inverted_index": {"Z.": [0]}}]}  # fmt: skip
    net = Net({})
    ft, why = client(tmp_path, net, lambda u, h: (200, {}, json.dumps(record))).full_text("10.1000/z")
    assert ft is None and "refused URL scheme" in why and net.calls == []
    assert client(tmp_path, Net({})).full_text("10.1000/z") == (None, why)  # cached


def test_the_claims_own_words_decide_its_kind():
    """Nit: a claim stating a number in its own words rests on that number even if its quote has none."""
    c = citecheck.Claim(Path("n.md"), 1, "u", "2607.00001", "abstract", "verifiers disagree on which citations",
                        "verifiers disagree on which citations The rate ranged to 18 %", frozenset())  # fmt: skip
    assert c.kind() == "numeric"


# ---- review round 2 on #584 ----

OLD_AND_NEW = """# Research: x

- An old claim (SOURCED, [Old paper](https://arxiv.org/abs/2601.00004), §2).
  against: "old claim failed replication" → none

- A new claim the branch adds (SOURCED, [New paper](https://arxiv.org/abs/2601.00005),
  §2).
  against: "new claim failed replication" → none
"""


def test_strict_rules_hold_only_for_claims_on_lines_the_branch_touched(tmp_path, monkeypatch):
    """B1: an edit to one line of an old note must not fail the note's untouched claims (they become notes); a claim
    on a changed line, even its paragraph's second line, stays strict; `changed=None` (`--all`) is strict for all."""
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.setattr(citecheck, "arxiv_entries", lambda ids: dict.fromkeys(ids, ("Paper", 1)))
    note = tmp_path / "n.md"
    note.write_text(OLD_AND_NEW)

    def texts(ident):
        return html(), ""

    _, problems, notes = citecheck.check_notes([note], texts=texts, changed={note: {6}})
    assert len(problems) == 1 and "2601.00005" in problems[0] and "no verbatim quote" in problems[0]
    assert any("2601.00004" in n and "untouched line" in n for n in notes)
    _, problems, _ = citecheck.check_notes([note], texts=texts, changed={note: {1}})
    assert problems == []  # a one-line unrelated edit: no claim fails
    _, problems, _ = citecheck.check_notes([note], texts=texts, changed=None)
    assert len(problems) == 2


def test_changed_lines_come_from_the_diff_and_an_untracked_note_is_all_new(tmp_path):
    old, new = tmp_path / "old.md", tmp_path / "new.md"
    old.write_text("a\nb\nc\nd\n")
    new.write_text("x\ny\n")
    diff = "diff --git a/old.md b/old.md\n--- a/old.md\n+++ b/old.md\n@@ -2,0 +3,2 @@\n+c\n+d\n"
    assert citecheck.changed_lines(diff, [new], tmp_path, [old, new]) == {old: {3, 4}, new: {1, 2}}


def test_cite_check_all_is_an_option():
    assert cli.build().parse_args(["cite-check", "--all", "n.md"]).all is True
    assert cli.build().parse_args(["cite-check", "n.md"]).all is False


def test_the_pdf_subprocess_runs_under_a_memory_limit():
    """Nit: pypdf's own caps cover known bombs; an address-space limit bounds the rest. Too little memory is no text."""
    assert fulltext.from_pdf(pdf_bytes(PDF_LINES), "u", memory=1_000_000) is None
    assert fulltext.from_pdf(pdf_bytes(PDF_LINES), "u") is not None


def test_a_cached_full_text_from_before_levels_still_reads(tmp_path):
    """Nit: a cache entry written before sections carried levels is read with depths from the headings."""
    net = Net({"https://arxiv.org/html/2607.00001": (200, long_html())})
    client(tmp_path, net).full_text("2607.00001")
    [path] = (tmp_path / "fulltext").glob("*.json")
    rec = json.loads(path.read_text())
    del rec["levels"]
    path.write_text(json.dumps(rec))
    ft, _ = client(tmp_path, Net({})).full_text("2607.00001")
    found = ft.locate("§3") if ft else None
    assert found and "six verifiers" in found[1]


# ---- numbers survive: math, table cells, footnotes (#698) ----

LATEXML_NUMBERS = """<html><body><article><section><h2>6 Results</h2>
<p>The big model reaches <math alttext="28.4" display="inline"><semantics><mn>28.4</mn>
<annotation encoding="application/x-tex">28.4</annotation></semantics></math> BLEU on ACL 2024<span class="ltx_note
ltx_role_footnote"><sup class="ltx_note_mark">4</sup><span class="ltx_note_outer"><span class="ltx_note_content"><sup
class="ltx_note_mark">4</sup><span class="ltx_tag ltx_tag_note">4</span>https://2024.aclweb.org/</span></span></span>.</p>
<table class="ltx_equation ltx_eqn_table"><tr><td class="ltx_eqn_cell"></td><td class="ltx_eqn_cell"><math
alttext="\\mathrm{Attention}(Q,K,V)=\\mathrm{softmax}(\\frac{QK^{T}}{\\sqrt{d_{k}}})V" display="block"><semantics><mi>A</mi>
</semantics></math></td><td class="ltx_eqn_eqno">(1)</td></tr></table>
<table class="ltx_tabular"><tr><th rowspan="2">Model</th><td colspan="2">BLEU</td><td></td><td colspan="2">FLOPs</td></tr>
<tr><td>EN-DE</td><td>EN-FR</td><td></td><td>EN-DE</td><td>EN-FR</td></tr>
<tr><th>Deep-Att + PosUnk</th><td></td><td>39.2</td><td></td><td></td><td><math alttext="1.0\\cdot 10^{20}">
<semantics><mn>1.0</mn><mo>⋅</mo><msup><mn>10</mn><mn>20</mn></msup></semantics></math></td></tr>
</table></section></article></body></html>"""


def numbers() -> str:
    return fulltext.from_markup(LATEXML_NUMBERS, "https://arxiv.org/html/1706.03762").whole()


def test_math_reads_as_its_latex_so_an_exponent_is_not_glued_to_its_base():
    text = numbers()
    assert "1.0\\cdot 10^{20}" in text and "1020" not in text
    assert "\\mathrm{Attention}(Q,K,V)=\\mathrm{softmax}(\\frac{QK^{T}}{\\sqrt{d_{k}}})V (1)" in text
    assert "reaches 28.4 BLEU" in text


def test_a_table_row_is_one_line_and_an_empty_cell_keeps_each_number_in_its_column():
    lines = numbers().splitlines()
    assert "Model [spans 2 rows] | BLEU [spans 2 columns] | | FLOPs [spans 2 columns]" in lines  # row 2 is one short
    assert "EN-DE | EN-FR | | EN-DE | EN-FR" in lines
    assert "Deep-Att + PosUnk | | 39.2 | | | 1.0\\cdot 10^{20}" in lines  # 39.2 under EN-FR, not EN-DE
    assert not any("|" in ln and "Attention" in ln for ln in lines)  # an equation's layout table has no cells


def test_a_footnote_mark_is_never_a_digit_glued_to_the_number_before_it():
    text = numbers()
    assert "ACL 2024[^4] [footnote 4: https://2024.aclweb.org/]" in text
    assert "2024 4" not in text and "20244" not in fulltext.normalise(text)


def test_a_quote_of_a_rows_words_still_matches_without_the_cell_bars():
    assert fulltext.contains(numbers(), "Deep-Att + PosUnk 39.2 1.0\\cdot 10^{20}")
    assert fulltext.contains(numbers(), "Deep-Att + PosUnk | | 39.2")


def test_a_full_text_cached_by_an_older_parser_is_read_again(tmp_path):
    net = Net({"https://arxiv.org/html/2607.00001": (200, long_html())})
    client(tmp_path, net).full_text("2607.00001")
    [path] = (tmp_path / "fulltext").glob("*.json")
    rec = json.loads(path.read_text())
    assert rec["format"] == fulltext.FORMAT
    del rec["format"]
    path.write_text(json.dumps(rec))
    assert lit.cached_full_texts(tmp_path) == []  # dev research search skips it too
    ft, _ = client(tmp_path, net).full_text("2607.00001")
    assert ft and net.calls == ["https://arxiv.org/html/2607.00001"] * 2


def test_a_table_inside_a_cell_stays_on_its_outer_row_and_an_unclosed_cell_ends_at_the_next():
    nested = "<table><tr><td>a</td><td><table><tr><td>x</td><td>y</td></tr><tr><td>z</td><td>w</td></tr></table></td>"
    nested += "<td>b</td></tr><tr><td>c</td></tr></table>"
    assert fulltext.from_markup(nested, "u").whole().splitlines()[-2:] == ["a | x | y / z | w | b", "c"]
    unclosed = "<table><tr><td colspan=2>a<td>b<td>c<tr><td>d</table><p>after</p>"
    assert fulltext.from_markup(unclosed, "u").whole().split("\n")[-3:] == [
        "a [spans 2 columns] | b | c",
        "d",
        "after",
    ]


F = fulltext.FORMAT


@pytest.mark.parametrize(("kind", "fmt", "reads"), [("html", F - 1, False), ("html", F + 1, False), ("xml", F - 1, False),
                                                    ("pdf", F - 1, True), ("text", F - 1, True), ("html", F, True)])  # fmt: skip
def test_only_markup_parsed_by_another_parser_version_is_read_again(kind, fmt, reads):
    rec = {"t": 0, "url": "u", "kind": kind, "sections": [["1 Intro", "text"]], "format": fmt}
    if reads:
        assert fulltext.from_record(rec) is not None
    else:
        with pytest.raises(KeyError):
            fulltext.from_record(rec)


# ---- LaTeX escapes in math alttext (#763) ----

IMPOSSIBLEBENCH = """<html><body><article><section id="S5" class="ltx_section">
<h2 class="ltx_title ltx_title_section">5  Results: Context Engineering</h2>
<section id="S5.SS3" class="ltx_subsection"><h3 class="ltx_title ltx_title_subsection">5.3 Effect of Feedback Loop</h3>
<div class="ltx_para"><p class="ltx_p">On Impossible-SWEbench, we find the strategy quite effective for OpenAI models,
lowering the cheating rate of GPT-5 from <math id="S5.SS3.p2.m1" class="ltx_Math" alttext="54\\%" display="inline"
intent=":literal"><semantics><mrow><mn>54</mn><mo>%</mo></mrow><annotation encoding="application/x-tex">54\\%</annotation>
</semantics></math> to <math id="S5.SS3.p2.m2" class="ltx_Math" alttext="9\\%" display="inline"><semantics><mrow><mn>9</mn>
<mo>%</mo></mrow></semantics></math> and o3 from 49% to 12%.</p></div></section></section></article></body></html>"""


def impossiblebench() -> fulltext.FullText:
    return fulltext.from_markup(IMPOSSIBLEBENCH, "https://arxiv.org/html/2510.20270")


@pytest.mark.parametrize(
    "quote",
    [
        "lowering the cheating rate of GPT-5 from 54% to 9%",  # as the PDF prints it
        "lowering the cheating rate of GPT-5 from 54\\% to 9\\%",  # as the alttext reads
        "lowering the cheating rate of GPT-5 from $54\\%$ to $9\\%$",  # with its math delimiters
    ],
)
def test_cite_check_accepts_a_percent_quoted_plain_or_as_latex(quote):
    problems, notes, _ = run(claim(quote, "§5.3"), impossiblebench())
    assert problems == [] and notes == []


@pytest.mark.parametrize(("latex", "plain"), [("\\%", "%"), ("\\&", "&"), ("\\_", "_"), ("\\#", "#"), ("\\$", "$")])
def test_a_latex_escape_of_a_plain_character_reads_as_that_character(latex, plain):
    assert fulltext.normalise(f"R{latex}D costs a{latex}b") == fulltext.normalise(f"R{plain}D costs a{plain}b")


def test_unescaping_never_changes_the_numbers():
    assert not fulltext.contains("the rate fell from 54\\% to 9\\% overall", "the rate fell from 5% to 49% overall")
    assert not fulltext.contains("the costs were 5$10 per run in total", "the costs were 510 per run in total")
    assert not fulltext.contains("the costs were 5$$10 per run in total", "the costs were 510 per run in total")
    assert not fulltext.contains("the costs were 5\\$10 per run in total", "the costs were 510 per run in total")
    assert fulltext.contains("the costs were 5$10 per run in total", "the costs were 5 10 per run in total")
    row = "Decision012$2.07$0.22$0.66$0.14"  # a PDF table row as pypdf extracts it, one cell per '$'
    assert not fulltext.contains(f"the {row} row of costs", "Decision012 2.070.22 0.66 row")
    assert fulltext.contains(f"the {row} row of costs", "Decision012 $2.07 $0.22 $0.66 $0.14 row")
    assert fulltext.contains("it cost \\$5 in total", "it cost $5 in total")
