"""#703: a SOURCED quote from a docs or web page is checked against the page's raw HTML (fetched through dev lit's
cache and shared full-text rate bucket), not against WebFetch's model extracts. Fixture pages, no network."""

import json
from pathlib import Path

import pytest

from devkit import citecheck, fulltext, lit

DOCS = "https://docs.example.org/billing"
BODY = "<html><head><title>Billing</title><script>var x = 'not prose';</script></head><body><nav>Home</nav><main>"
BODY += "<h1>About billing</h1><p>GitHub Actions usage is free for self-hosted runners.</p>"
BODY += "<p>" + "Further words about minutes, storage and spending limits. " * 30 + "</p></main></body></html>"
SPA = (
    "<html><body><div id='root'></div><noscript>You need to enable JavaScript to run this app.</noscript></body></html>"
)


def page(body: str = BODY, url: str = DOCS) -> fulltext.FullText:
    return fulltext.from_markup(body, url)


def claims(text: str) -> list[citecheck.Claim]:
    return citecheck.claims(Path("n.md"), text, pages=True)


def web(quote: str, url: str = DOCS, line: int = 3) -> citecheck.Claim:
    return citecheck.Claim(Path("note.md"), line, url, url, "", quote, quote, frozenset())


def run(found, pages, lenient=False, strict=lambda c: True):
    return citecheck.check_pages(found, pages, lenient, strict)


# ---- which quotes rest on a page ----


def test_a_sourced_quote_before_a_docs_citation_is_a_page_claim():
    note = f'- Self-hosted is free: "GitHub Actions usage is free for self-hosted runners" (SOURCED, [Billing]({DOCS}), GitHub Docs, 2026).\n'
    (c,) = claims(note)
    assert c.url == DOCS and c.quote == "GitHub Actions usage is free for self-hosted runners"


def test_paper_claims_are_not_page_claims_and_page_claims_are_not_paper_claims():
    note = (
        '- A: "ranged from 3 % to 18 % depending on it" (SOURCED, [P](https://arxiv.org/abs/2607.00001), §3.2).\n'
        f'- B: "GitHub Actions usage is free for self-hosted runners" (SOURCED, [Billing]({DOCS})).\n'
    )
    assert [c.url for c in claims(note)] == [DOCS]
    assert [c.ident for c in citecheck.claims(Path("n.md"), note)] == ["2607.00001"]


def test_a_page_cited_beside_a_paper_is_left_to_the_paper():
    """The quote is the paper's; the repository link beside it is not where it was read."""
    note = '- "ranged from 3 % to 18 % depending on it" (SOURCED, [P](https://arxiv.org/abs/2607.00001), §3.2, [code](https://github.com/a/b)).\n'
    assert claims(note) == []


def test_a_page_link_needs_its_own_sourced_label():
    note = f'- SOURCED elsewhere in the item. A phrase "quoted for emphasis only here" and [an issue]({DOCS}).\n'
    assert claims(note) == []
    note = f'- "GitHub Actions usage is free for self-hosted runners" (BELIEVED, [Billing]({DOCS})).\n'
    assert claims(note) == []


# ---- the rules ----


def test_a_quote_holding_inline_code_reads_as_elided_there():
    note = f'- "The `cacheCreation` type counts cache writes with both lifetimes" (SOURCED, [Monitoring]({DOCS})).\n'
    (c,) = claims(note)
    assert c.quote == "The … type counts cache writes with both lifetimes"


def test_a_short_quoted_word_is_skipped_not_straddled_into_a_quote():
    note = f'- It is "alpha" for traces, and its README says "there is no guarantee that names stay" (SOURCED, [R]({DOCS})).\n'
    (c,) = claims(note)
    assert c.quote == "there is no guarantee that names stay"


def test_a_quote_in_the_page_passes():
    problems, notes = run([web("GitHub Actions usage is free for self-hosted runners")], lambda u: (page(), ""))
    assert problems == [] and notes == []


def test_a_paraphrase_not_in_the_page_fails():
    problems, _ = run([web("Self-hosted runners cost nothing on GitHub Actions")], lambda u: (page(), ""))
    assert len(problems) == 1 and "quote not in the page" in problems[0] and DOCS in problems[0]


def test_script_and_nav_text_is_not_the_page_prose():
    problems, _ = run([web("var x = 'not prose'")], lambda u: (page(), ""))
    assert problems and "quote not in the page" in problems[0]


def test_a_page_its_scripts_render_is_a_note_naming_it():
    spa = "https://app.example.org/docs"
    problems, notes = run(
        [web("GitHub Actions usage is free for self-hosted runners", spa)], lambda u: (page(SPA, u), "")
    )
    assert problems == [] and len(notes) == 1 and spa in notes[0] and "script" in notes[0]


def test_a_quote_found_on_a_short_page_still_passes():
    short = "<p>GitHub Actions usage is free for self-hosted runners.</p>"
    problems, notes = run([web("GitHub Actions usage is free for self-hosted runners")], lambda u: (page(short), ""))
    assert problems == [] and notes == []


def test_an_unreadable_page_is_a_note_and_a_transient_one_a_problem_unless_lenient():
    c = web("GitHub Actions usage is free for self-hosted runners")
    problems, notes = run([c], lambda u: (None, "HTTP 403"))
    assert problems == [] and "HTTP 403" in notes[0]

    def down(url):
        raise lit.SourceError("fulltext: HTTP 503 after 2 tries")

    problems, _ = run([c], down)
    assert "not reachable now" in problems[0]
    problems, notes = run([c], down, lenient=True)
    assert problems == [] and "not reachable now" in notes[0]


def test_a_quote_held_by_any_page_its_citation_names_passes():
    other = "https://docs.example.org/other"
    found = [web("GitHub Actions usage is free for self-hosted runners", u) for u in (other, DOCS)]
    texts = {DOCS: page(), other: page("<p>Nothing relevant.</p>" * 50, other)}
    problems, _ = run(found, lambda u: (texts[u], ""))
    assert problems == []


def test_each_page_is_read_once_per_run():
    calls = []

    def pages(url):
        calls.append(url)
        return page(), ""

    run([web("GitHub Actions usage is free for self-hosted runners", line=n) for n in (3, 9)], pages)
    assert calls == [DOCS]


def test_a_too_short_quote_on_a_page_is_not_checked():
    calls = []
    run([web("free runners ... and nothing else here")], lambda u: calls.append(u) or (page(), ""))
    assert calls == []


def test_an_untouched_line_reports_a_note():
    problems, notes = run(
        [web("Self-hosted runners cost nothing on GitHub")], lambda u: (page(), ""), strict=lambda c: False
    )
    assert problems == [] and citecheck.UNTOUCHED in notes[0]


# ---- fetching: raw HTML, cached, the shared bucket ----


def client(tmp_path, get) -> lit.Client:
    """A client whose clock moves only when it sleeps, so a bucket's wait never spins."""
    clock = [1_000_000.0]
    return lit.Client(
        tmp_path, get=get, clock=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s), env={}
    )


def test_the_page_is_fetched_raw_once_through_the_shared_full_text_bucket(tmp_path):
    calls = []

    def get(url, headers):
        calls.append(url)
        return 200, {}, BODY

    ft, why = citecheck.page_text(client(tmp_path, get), DOCS + "#self-hosted")
    assert ft and why == "" and fulltext.contains(ft.whole(), "GitHub Actions usage is free for self-hosted runners")
    again = client(tmp_path, lambda u, h: (500, {}, ""))  # another worktree: served from the cache
    assert (cached := citecheck.page_text(again, DOCS)[0]) and cached.whole() == ft.whole()
    assert calls == [DOCS]  # the fragment is not a page of its own
    assert "fulltext" in json.loads((tmp_path / "buckets.json").read_text())


def test_a_refused_page_is_none_and_a_transient_one_raises(tmp_path):
    ft, why = citecheck.page_text(client(tmp_path, lambda u, h: (403, {}, "")), DOCS)
    assert ft is None and "403" in why
    with pytest.raises(lit.SourceError):
        citecheck.page_text(client(tmp_path, lambda u, h: (503, {}, "")), DOCS + "/x")


def test_a_page_cut_at_the_cap_says_so_and_a_quote_missing_from_it_is_a_note(tmp_path):
    long = BODY.replace("</main>", "<p>" + "x" * citecheck.PAGE_CAP + "</p></main>")[: citecheck.PAGE_CAP]
    ft, why = citecheck.page_text(client(tmp_path, lambda u, h: (200, {}, long)), DOCS)
    assert ft and "cut at 2 MB" in why
    problems, notes = run([web("Self-hosted runners cost nothing on GitHub")], lambda u: (ft, why))
    assert problems == [] and "cut at 2 MB" in notes[0]
    problems, notes = run([web("GitHub Actions usage is free for self-hosted runners")], lambda u: (ft, why))
    assert problems == notes == []


def test_a_pdf_link_is_none(tmp_path):
    ft, why = citecheck.page_text(client(tmp_path, lambda u, h: (200, {}, "%PDF-1.7 ...")), "https://example.org/a.pdf")
    assert ft is None and "PDF" in why


def test_cite_check_fails_a_paraphrased_docs_quote(tmp_path, monkeypatch):
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.setattr(citecheck, "_get", lambda url, timeout=20: (200, {}, ""))
    note = tmp_path / "n.md"
    note.write_text(f'# x\n\n- "Self-hosted runners cost nothing on GitHub" (SOURCED, [Billing]({DOCS})).\n')
    _, problems, _ = citecheck.check_notes([note], texts=lambda i: (None, ""), pages=lambda u: (page(), ""))
    assert any("quote not in the page" in p for p in problems)
    note.write_text(f'# x\n\n- "GitHub Actions usage is free for self-hosted runners" (SOURCED, [Billing]({DOCS})).\n')
    _, problems, _ = citecheck.check_notes([note], texts=lambda i: (None, ""), pages=lambda u: (page(), ""))
    assert problems == []
