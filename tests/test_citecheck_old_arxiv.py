"""#850: cite-check reads an old arXiv id (math-ph/0609050) in an abs, pdf, html or e-print link, with or without a
subject class (math.PR/0601001) or a pinned version, and as a bare id in text: it checks the title, notes the version
as it does for a new id, and reads the quote in the pinned version's text. No network."""

import pytest

from devkit import citecheck
from tests.test_citecheck_versions import TITLE, arxiv_api, atom, check, html, note

MEZZADRI = "math-ph/0609050"
MEZZADRI_TITLE = "How to generate random matrices from the classical compact groups"


def test_the_arxiv_entry_of_an_old_id_keys_it_by_its_whole_id_and_latest_version(monkeypatch):
    """The real answer's id is http://arxiv.org/abs/math-ph/0609050v2: the archive is part of the id."""
    monkeypatch.setattr(
        citecheck,
        "_get",
        lambda url, timeout=20: (200, {}, atom((f"{MEZZADRI}v2", MEZZADRI_TITLE), ("solv-int/9901001", TITLE))),
    )
    assert citecheck.arxiv_entries([MEZZADRI, "solv-int/9901001"]) == {
        MEZZADRI: (MEZZADRI_TITLE, 2),
        "solv-int/9901001": (TITLE, 0),
    }


@pytest.mark.parametrize(
    "url",
    [
        f"https://arxiv.org/abs/{MEZZADRI}v2",
        f"https://arxiv.org/pdf/{MEZZADRI}v2.pdf",
        f"https://arxiv.org/html/{MEZZADRI}v2",
        f"https://arxiv.org/e-print/{MEZZADRI}v2",
    ],
)
def test_an_old_id_link_pins_its_version_in_any_link_form(tmp_path, monkeypatch, url):
    problems, notes, asked = check(tmp_path, monkeypatch, note(url))
    assert problems == []
    assert asked == [f"{MEZZADRI}v2"]  # the quote is read in v2's text
    assert any("v2 is pinned" in n and "v4" in n and f"dev lit read {MEZZADRI}v4" in n for n in notes)


def test_an_unversioned_old_id_link_names_its_latest_version(tmp_path, monkeypatch):
    problems, notes, asked = check(tmp_path, monkeypatch, note(f"https://arxiv.org/abs/{MEZZADRI}"))
    assert problems == [] and asked == [MEZZADRI]
    [pin] = [n for n in notes if "pins no version" in n]
    assert f"https://arxiv.org/abs/{MEZZADRI}v4" in pin


def test_a_subject_class_link_is_asked_and_read_by_the_archive_id(tmp_path, monkeypatch):
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    api = arxiv_api(monkeypatch, 4)
    path = tmp_path / "n.md"
    path.write_text(note("https://arxiv.org/abs/math.PR/0601001v4"))
    read: list[str] = []
    _, problems, notes = citecheck.check_notes([path], texts=lambda i: (read.append(i), (html(), ""))[1])
    assert api == ["math/0601001"] and read == ["math/0601001v4"]
    assert problems == [] and not any("version" in n for n in notes)


def test_a_pin_past_the_latest_of_an_old_id_is_a_problem(tmp_path, monkeypatch):
    problems, _, _ = check(
        tmp_path, monkeypatch, note(f"https://arxiv.org/abs/{MEZZADRI}v9"), texts=lambda i: (None, "HTTP 404")
    )
    assert any(f"arXiv id {MEZZADRI} has no v9" in p for p in problems)


def test_an_old_id_arxiv_does_not_have_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.setattr(citecheck, "_get", lambda url, timeout=20: (200, {}, atom()))
    path = tmp_path / "n.md"
    path.write_text("# Research: x\n\nSee [A paper that is not there](https://arxiv.org/abs/hep-th/9901001).\n")
    _, problems, _ = citecheck.check_notes([path], texts=lambda i: (None, "HTTP 404"))
    assert any("arXiv id hep-th/9901001 does not exist" in p for p in problems)


def test_the_title_of_an_old_id_link_is_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.setattr(citecheck, "_get", lambda url, timeout=20: (200, {}, atom((f"{MEZZADRI}v2", MEZZADRI_TITLE))))
    path = tmp_path / "n.md"
    path.write_text(
        f"# Research: x\n\nSee [{MEZZADRI_TITLE}](https://arxiv.org/abs/{MEZZADRI}v2) and "
        f"[Sampling Haar unitaries by rejection](https://arxiv.org/abs/{MEZZADRI}v2).\n"
    )
    _, problems, _ = citecheck.check_notes([path], texts=lambda i: (None, ""))
    assert [p for p in problems if "does not match arXiv title" in p] == [
        f"n.md: [Sampling Haar unitaries by rejection](https://arxiv.org/abs/{MEZZADRI}v2): link text does not match "
        f"arXiv title {MEZZADRI_TITLE!r}"
    ]


@pytest.mark.parametrize(
    ("text", "ids"),
    [
        (f"as in arXiv:{MEZZADRI}v2 shows", [MEZZADRI]),
        (f"Mezzadri ({MEZZADRI}) shows", [MEZZADRI]),
        ("arXiv:math.PR/0601001", ["math.PR/0601001"]),
        ("see src/1234567 and docs/math-ph/0609050 and xmath-ph/0609050", []),
    ],
)
def test_a_bare_old_id_in_text_is_found_and_a_path_is_not(text, ids):
    assert citecheck.BARE_ARXIV.findall(text) == ids


def test_a_bare_old_id_is_checked_against_arxiv_once_with_its_link(tmp_path, monkeypatch):
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    api = arxiv_api(monkeypatch, 2)
    path = tmp_path / "n.md"
    path.write_text(
        f"# Research: x\n\nThe group is Haar (arXiv:math.PR/0601001; [{TITLE}](https://arxiv.org/abs/math/0601001v2)) "
        f"and see arXiv:{MEZZADRI}.\n"
    )
    citecheck.check_notes([path], texts=lambda i: (None, ""))
    assert sorted(api) == [MEZZADRI, "math/0601001"]


def test_a_sourced_claim_on_an_old_id_passes_with_its_quote_and_pin(tmp_path, monkeypatch):
    problems, notes, asked = check(tmp_path, monkeypatch, note(f"https://arxiv.org/abs/{MEZZADRI}v4"))
    assert problems == [] and asked == [f"{MEZZADRI}v4"]
    assert not any("version" in n for n in notes)


@pytest.mark.parametrize("ident", [f"arXiv:{MEZZADRI}", "arXiv:2401.12345v2", "(hep-th/9901001)"])
def test_a_bare_arxiv_id_beside_an_unlabelled_link_is_not_a_number(tmp_path, ident):
    """Found on #850: the digits of a bare id made '[T](link)' read as a link beside a number (#725)."""
    text = f"# Research: x\n\n- Same paper: see {ident} and [{TITLE}](https://arxiv.org/abs/math/0601001v3).\n"
    assert citecheck.unlabelled(tmp_path / "n.md", text) == []
    assert citecheck.unlabelled(tmp_path / "n.md", text.replace("Same paper", "Same 12 papers")) != []
