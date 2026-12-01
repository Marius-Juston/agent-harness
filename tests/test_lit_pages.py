"""`dev lit read <id> --page N` renders one page of a paper's PDF as a PNG for the Read tool (#700). No network: every
answer is scripted, and pdftoppm is a script on PATH or a scripted subprocess.run."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from devkit import cli, lit, pdfpage
from tests.test_fulltext import pdf_bytes
from tests.test_lit import OA
from tests.test_lit_reach import client, record

PDF = pdf_bytes(["Figure 3: reward over training steps", "PPO reaches 0.62 after 1M steps"])
AX = "https://arxiv.org/pdf/1707.06347"
PNG = b"\x89PNG\r\n\x1a\n"
# pdftoppm as the gate sees it, run for real through subprocess: -singlefile writes <last argument>.png; a one-page
# PDF has no page 2, which poppler refuses with exit 99 and this message.
SCRIPT = """#!/bin/sh
for last; do :; done
if [ "$2" != 1 ]; then echo "Wrong page range given: the first page ($2) can not be after the last page (1)." >&2; exit 99; fi
printf '\\211PNG\\r\\n\\032\\n' > "$last.png"
"""


def fake_pdftoppm(calls: list[list[str]], code: int = 0, stderr: bytes = b""):
    """A scripted pdftoppm: records its command, and on success writes a PNG where -singlefile would."""

    def run(cmd, **kw):
        calls.append(cmd)
        if code == 0:
            Path(cmd[-1] + ".png").write_bytes(PNG)
        return subprocess.CompletedProcess(cmd, code, b"", stderr)

    return run


def which(_name: str) -> str:
    return "/usr/bin/pdftoppm"


@pytest.fixture
def on_path(tmp_path, monkeypatch) -> Path:
    """An executable pdftoppm (SCRIPT) first on PATH."""
    exe = tmp_path / "bin" / "pdftoppm"
    exe.parent.mkdir()
    exe.write_text(SCRIPT)
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{exe.parent}:{os.environ.get('PATH', '')}")
    return exe


def test_an_arxiv_page_is_written_as_a_png_and_its_path_printed(tmp_path, on_path):
    c, calls = client(tmp_path / "lit", {AX: (200, PDF)})
    code, text = pdfpage.read(c, "1707.06347", 1, tmp_path / "pages")
    path = Path(text.splitlines()[0])
    assert code == 0 and path.is_absolute() and path.parent == (tmp_path / "pages").resolve()
    assert path.read_bytes().startswith(PNG) and path.name == "1707.06347-p1.png"
    assert "page 1 of https://arxiv.org/pdf/1707.06347" in text and "`read-from-plot`" in text
    assert calls == [AX]


def test_a_page_past_the_last_one_is_refused_with_pdftoppms_reason(tmp_path, on_path):
    c, _ = client(tmp_path / "lit", {AX: (200, PDF)})
    code, text = pdfpage.read(c, "1707.06347", 3, tmp_path / "pages")
    assert code == 1 and "could not render page 3 (exit 99)" in text and "the last page (1)" in text
    assert not list((tmp_path / "pages").glob("*.png"))


def test_the_page_is_rendered_alone_at_the_vision_long_edge_under_limits(tmp_path):
    c, _ = client(tmp_path / "lit", {AX: (200, PDF)})
    calls: list[list[str]] = []
    code, text = pdfpage.read(c, "1707.06347", 7, tmp_path / "pages", fake_pdftoppm(calls), which)
    assert code == 0 and text.startswith(str((tmp_path / "pages" / "1707.06347-p7.png").resolve()))
    cmd = calls[0]
    assert cmd[:3] == ["/usr/bin/pdftoppm", "-f", "7"] and cmd[3:5] == ["-l", "7"]
    assert "-singlefile" in cmd and cmd[cmd.index("-scale-to") + 1] == str(pdfpage.LONG_EDGE)


def test_without_pdftoppm_the_message_names_its_package_for_the_owner(tmp_path):
    c, _ = client(tmp_path / "lit", {AX: (200, PDF)})
    code, text = pdfpage.read(c, "1707.06347", 1, tmp_path / "pages", fake_pdftoppm([]), lambda _n: None)
    assert code == 1 and "pdftoppm is not on PATH" in text and "poppler-utils" in text and "Ask the owner" in text


def test_a_failed_render_never_leaves_an_earlier_png_to_be_read(tmp_path):
    c, _ = client(tmp_path / "lit", {AX: (200, PDF)})
    stale = tmp_path / "pages" / "1707.06347-p2.png"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(PNG)
    run = fake_pdftoppm([], 1, b"Syntax Error: Couldn't read xref table\n")
    code, text = pdfpage.read(c, "1707.06347", 2, tmp_path / "pages", run, which)
    assert code == 1 and "Couldn't read xref table" in text and not stale.exists()


def test_a_render_over_its_time_limit_is_refused(tmp_path):
    c, _ = client(tmp_path / "lit", {AX: (200, PDF)})

    def slow(cmd, **kw):
        assert kw["timeout"] == pdfpage.SECONDS and kw["preexec_fn"] is pdfpage._limit
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])

    code, text = pdfpage.read(c, "1707.06347", 1, tmp_path / "pages", slow, which)
    assert code == 1 and "within 60 s" in text


def test_page_numbers_count_from_one(tmp_path):
    c, calls = client(tmp_path / "lit", {AX: (200, PDF)})
    assert pdfpage.read(c, "1707.06347", 0, tmp_path / "pages", fake_pdftoppm([]), which) == (
        1,
        "--page counts from 1, not 0",
    )
    assert calls == []


# ---- finding the PDF ----


def test_the_pdf_is_fetched_once_and_cached_and_a_named_version_is_kept(tmp_path):
    c, calls = client(tmp_path / "lit", {AX: (200, PDF)})
    for _ in range(2):
        assert pdfpage.read(c, "arXiv:1707.06347v2", 1, tmp_path / "pages", fake_pdftoppm([]), which)[0] == 0
    assert calls == [AX + "v2"]
    assert [p.read_bytes() for p in (tmp_path / "lit" / "pdf").glob("*.pdf")] == [PDF]  # written whole, as bytes
    c.clock.t += lit.CACHE_DAYS * 86400  # a week on: fetched again
    pdfpage.read(c, "arXiv:1707.06347v2", 1, tmp_path / "pages", fake_pdftoppm([]), which)
    assert calls == [AX + "v2", AX + "v2"]


def test_an_arxiv_doi_reads_arxivs_pdf(tmp_path):
    c, calls = client(tmp_path / "lit", {AX: (200, PDF)})
    assert pdfpage.read(c, "10.48550/arXiv.1707.06347", 1, tmp_path / "pages", fake_pdftoppm([]), which)[0] == 0
    assert calls == [AX]


def test_a_doi_reads_its_open_access_pdf_or_the_pdf_its_landing_page_names(tmp_path):
    pdf = "https://repo.example.org/paper.pdf"
    c, _ = client(tmp_path / "lit", {OA: (200, record("10.1000/p", oa_url=pdf)), pdf: (200, PDF)})
    code, text = pdfpage.read(c, "10.1000/p", 1, tmp_path / "pages", fake_pdftoppm([]), which)
    assert code == 0 and f"page 1 of {pdf}" in text and "10.1000_p-p1.png" in text.splitlines()[0]
    page = "https://repo.example.org/item/9"
    meta = f'<html><meta name="citation_pdf_url" content="{pdf}"><p>Abstract only.</p></html>'
    c, _ = client(tmp_path / "lit2", {OA: (200, record("10.1000/q", oa_url=page)), page: (200, meta), pdf: (200, PDF)})
    code, text = pdfpage.read(c, "10.1000/q", 1, tmp_path / "pages", fake_pdftoppm([]), which)
    assert code == 0 and f"page 1 of {pdf}" in text


def test_no_pdf_anywhere_says_what_was_tried(tmp_path):
    page = "https://repo.example.org/item/9"
    c, _ = client(tmp_path / "lit", {OA: (200, record("10.1000/r", oa_url=page)), page: (200, "<p>Abstract</p>")})
    code, text = pdfpage.read(c, "10.1000/r", 1, tmp_path / "pages", fake_pdftoppm([]), which)
    assert code == 1 and text == f"no PDF for 10.1000/r: {page}: not a PDF"
    c, _ = client(tmp_path / "lit2", {OA: (200, record("10.1000/s"))})
    assert pdfpage.read(c, "10.1000/s", 1, tmp_path / "pages", fake_pdftoppm([]), which) == (
        1,
        "no PDF for 10.1000/s: no open-access link",
    )


# ---- review round 1: one test per surviving mutant ----

S2 = "https://api.semanticscholar.org/graph/v1/paper/DOI:10.1000/a"


def test_arxivs_pdf_takes_arxivs_rate_bucket_and_any_other_host_the_full_text_one():
    assert pdfpage._bucket("https://arxiv.org/pdf/1707.06347") == "arxiv"
    assert pdfpage._bucket("https://export.arxiv.org/pdf/1707.06347") == "arxiv"
    assert pdfpage._bucket("https://repo.example.org/a.pdf") == "fulltext"
    assert pdfpage._bucket("https://arxiv.org.example.com/a.pdf") == "fulltext"


def test_the_first_pdf_a_landing_page_names_is_taken_and_the_next_never_asked(tmp_path):
    page, first, second = (
        "https://repo.example.org/item/9",
        "https://repo.example.org/1.pdf",
        "https://repo.example.org/2",
    )
    meta = (
        f'<meta name="citation_pdf_url" content="{first}"><meta name="citation_fulltext_html_url" content="{second}">'
    )
    answers = {OA: (200, record("10.1000/t", oa_url=page)), page: (200, meta), first: (200, PDF), second: (200, PDF)}
    c, calls = client(tmp_path / "lit", answers)
    code, text = pdfpage.read(c, "10.1000/t", 1, tmp_path / "pages", fake_pdftoppm([]), which)
    assert code == 0 and f"page 1 of {first}" in text and second not in calls


def test_a_render_that_exits_0_without_a_png_is_a_failure(tmp_path):
    c, _ = client(tmp_path / "lit", {AX: (200, PDF)})

    def silent(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    code, text = pdfpage.read(c, "1707.06347", 1, tmp_path / "pages", silent, which)
    assert code == 1 and "could not render page 1 (exit 0): no output" in text


def test_a_doi_no_source_knows_is_a_definite_none_and_an_outage_is_transient(tmp_path):
    c, _ = client(tmp_path / "lit", {})
    assert pdfpage.read(c, "10.1000/z", 1, tmp_path / "pages", fake_pdftoppm([]), which) == (
        1,
        "no PDF for 10.1000/z: no record for 10.1000/z",
    )
    c, _ = client(tmp_path / "lit2", {"https://": (503, "")})
    with pytest.raises(lit.SourceError, match=r"no record for 10\.1000/z"):
        pdfpage.read(c, "10.1000/z", 1, tmp_path / "pages", fake_pdftoppm([]), which)


def test_a_pdf_of_exactly_the_cap_is_read_and_one_byte_more_is_refused(tmp_path, monkeypatch):
    c, _ = client(tmp_path / "lit", {AX: (200, PDF)})
    monkeypatch.setattr(pdfpage.fulltext, "PDF_MAX_BYTES", len(PDF))
    assert pdfpage.read(c, "1707.06347", 1, tmp_path / "pages", fake_pdftoppm([]), which)[0] == 0
    c, _ = client(tmp_path / "lit2", {AX: (200, PDF)})
    monkeypatch.setattr(pdfpage.fulltext, "PDF_MAX_BYTES", len(PDF) - 1)
    code, text = pdfpage.read(c, "1707.06347", 1, tmp_path / "pages", fake_pdftoppm([]), which)
    assert code == 1 and f"over {len(PDF) - 1} bytes" in text


def test_a_doi_with_an_arxiv_id_falls_back_to_its_open_access_pdf_when_arxiv_has_none(tmp_path):
    pdf = "https://journal.example.org/a.pdf"
    s2 = {"paperId": "abc", "title": "A", "externalIds": {"DOI": "10.1000/a", "ArXiv": "2101.00001"},
          "openAccessPdf": {"url": pdf}}  # fmt: skip
    answers = {S2: (200, json.dumps(s2)), "https://arxiv.org/pdf/2101.00001": (404, ""), pdf: (200, PDF)}
    c, calls = client(tmp_path / "lit", answers)
    code, text = pdfpage.read(c, "10.1000/a", 1, tmp_path / "pages", fake_pdftoppm([]), which)
    assert code == 0 and f"page 1 of {pdf}" in text
    assert calls.index("https://arxiv.org/pdf/2101.00001") < calls.index(pdf)


def test_a_link_that_is_not_http_is_never_opened(tmp_path):
    c, calls = client(tmp_path / "lit", {OA: (200, record("10.1000/f", oa_url="file:///etc/passwd"))})
    code, text = pdfpage.read(c, "10.1000/f", 1, tmp_path / "pages", fake_pdftoppm([]), which)
    assert code == 1 and "refused URL scheme 'file'" in text and not any(u.startswith("file:") for u in calls)


def test_a_landing_page_pdf_on_a_private_host_is_never_fetched(tmp_path):
    """#746's class: a meta tag names the PDF, so its host is checked like any copy dev lit read fetches."""
    page, inner = "https://repo.example.org/item/9", "http://169.254.169.254/latest/paper.pdf"
    meta = f'<html><meta name="citation_pdf_url" content="{inner}"><p>Abstract only.</p></html>'
    answers = {OA: (200, record("10.1000/m", oa_url=page)), page: (200, meta), inner: (200, PDF)}
    c, calls = client(tmp_path / "lit", answers)
    code, text = pdfpage.read(c, "10.1000/m", 1, tmp_path / "pages", fake_pdftoppm([]), which)
    assert code == 1 and f"{inner}: refused host (private address)" in text and inner not in calls


def test_an_arxiv_outage_is_transient(tmp_path):
    c, _ = client(tmp_path / "lit", {AX: (503, b"")})
    with pytest.raises(lit.SourceError, match="after 2 tries"):
        pdfpage.read(c, "1707.06347", 1, tmp_path / "pages", fake_pdftoppm([]), which)
    assert not (tmp_path / "lit" / "pdf").exists() or not list((tmp_path / "lit" / "pdf").glob("*.pdf"))


def test_the_cli_renders_a_page_under_the_worktrees_scratch_and_takes_no_section(
    tmp_path, monkeypatch, capsys, on_path
):
    c, _ = client(tmp_path / "lit", {AX: (200, PDF)})
    monkeypatch.setattr(lit, "client", lambda: c)
    monkeypatch.setattr(cli, "root", lambda: tmp_path)
    assert cli.run_lit(cli.build().parse_args(["lit", "read", "1707.06347", "--page", "1"])) == 0
    out = capsys.readouterr().out
    assert out.startswith(str(tmp_path / ".scratch" / "lit-pages" / "1707.06347-p1.png"))
    assert Path(out.splitlines()[0]).read_bytes().startswith(PNG)
    assert cli.run_lit(cli.build().parse_args(["lit", "read", "1707.06347", "--page", "1", "--section", "3"])) == 2
    assert "takes no --section or --source" in capsys.readouterr().err
