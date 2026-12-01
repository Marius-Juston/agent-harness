"""#701: a SOURCED claim on arXiv pins the version its quote was read in. cite-check notes an unversioned link and a
pinned version older than the latest (which the arXiv API entry it already fetches names), and checks the quote
against the pinned version's text; `dev lit read <id>vN` reads that version, not the current one. No network."""

import hashlib
import json
import time
import urllib.parse
from pathlib import Path

from devkit import citecheck, eprint, fulltext, lit

PAPERS = Path(__file__).parent / "fixtures" / "papers"
QUOTE = '"ranged from 3 % to 18 % depending only on the verifier\'s strictness"'
AGAINST = '\n  against: "verifier strictness replication" → none contrary in 20 results\n'
TITLE = "Evaluating Citation Faithfulness"


def note(url: str) -> str:
    return f"# Research: x\n\n- The rate moves: {QUOTE} (SOURCED, [{TITLE}]({url}), Goo 2026, §3.2).{AGAINST}"


def html(url: str = "https://arxiv.org/html/2607.00001") -> fulltext.FullText:
    return fulltext.from_markup((PAPERS / "latexml.html").read_text(), url)


def atom(*entries: tuple[str, str]) -> str:
    """An arXiv API answer: each entry's id is its latest version's abs URL."""
    body = "".join(f"<entry><id>http://arxiv.org/abs/{i}</id><title>{t}</title></entry>" for i, t in entries)
    return f'<feed xmlns="http://www.w3.org/2005/Atom">{body}</feed>'


def arxiv_api(monkeypatch, latest: int) -> list[str]:
    """The arXiv API at the network edge: every id asked for exists at v`latest`. Returns the ids each call asked."""
    asked: list[str] = []

    def get(url, timeout=20):
        ids = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["id_list"][0].split(",")
        asked.extend(ids)
        return 200, {}, atom(*((f"{i}v{latest}", TITLE) for i in ids))

    monkeypatch.setattr(citecheck, "_get", get)
    return asked


def check(tmp_path, monkeypatch, text, latest=4, changed=None, texts=None):
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    arxiv_api(monkeypatch, latest)
    path = tmp_path / "n.md"
    path.write_text(text)
    asked: list[str] = []

    def read(ident):
        asked.append(ident)
        return html(f"https://arxiv.org/html/{ident}"), ""

    _, problems, notes = citecheck.check_notes(
        [path], texts=texts or read, changed=None if changed is None else {path: changed}
    )
    return problems, notes, asked


# ---- the latest version, from the entry the title check already fetches ----


def test_the_arxiv_entry_gives_the_title_and_the_latest_version_in_one_call(monkeypatch):
    calls = []

    def get(url, timeout=20):
        calls.append(url)
        return 200, {}, atom(("2605.17062v4", "The  Range\n Shrinks"), ("2607.00001v1", TITLE))

    monkeypatch.setattr(citecheck, "_get", get)
    assert citecheck.arxiv_entries(["2605.17062", "2607.00001"]) == {
        "2605.17062": ("The Range Shrinks", 4),
        "2607.00001": (TITLE, 1),
    }
    assert len(calls) == 1


def test_a_cached_record_without_a_version_is_asked_again(tmp_path, monkeypatch):
    """A record cached before #701 holds only the title: the version note needs the entry once more."""
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    citecheck.save_cache(tmp_path / "cite-cache.json", {"arxiv:2607.00001": {"t": time.time(), "title": TITLE}})
    asked = arxiv_api(monkeypatch, 2)
    path = tmp_path / "n.md"
    path.write_text(note("https://arxiv.org/abs/2607.00001v1"))
    _, _, notes = citecheck.check_notes([path], texts=lambda ident: (html(), ""))
    assert asked == ["2607.00001"]
    assert any("v1" in n and "v2" in n for n in notes)


def test_a_pin_past_the_cached_latest_asks_arxiv_again_before_failing(tmp_path, monkeypatch):
    """Review round 1 on #754: v5 came out while the cache still says v4. Pinning v5 (what the v4 note asks for) must
    not fail 'has no v5' for the cache's 14 days; a fresh record that agrees with every pin is not asked again."""
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    cached = {"t": time.time(), "title": TITLE, "version": 4}
    citecheck.save_cache(tmp_path / "cite-cache.json", {"arxiv:2607.00001": cached})
    asked = arxiv_api(monkeypatch, 5)
    path = tmp_path / "n.md"
    path.write_text(note("https://arxiv.org/abs/2607.00001v5"))
    problems, notes = citecheck.check_notes([path], texts=lambda ident: (html(), ""))[1:]
    assert asked == ["2607.00001"]
    assert not any("has no v5" in x or "v4" in x for x in problems + notes)
    asked.clear()
    citecheck.check_notes([path], texts=lambda ident: (html(), ""))
    assert asked == []  # the record now says v5


def test_a_link_after_a_missing_id_is_still_checked(tmp_path, monkeypatch):
    """Nit, review round 1 on #754: a missing id ends only its own link's checks."""
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)

    def get(url, timeout=20):
        return 200, {}, atom(("2607.00001v4", TITLE))  # 2601.99999 does not exist

    monkeypatch.setattr(citecheck, "_get", get)
    path = tmp_path / "n.md"
    path.write_text(
        "# Research: x\n\nSee [Gone paper title here](https://arxiv.org/abs/2601.99999) and "
        f"[{TITLE}](https://arxiv.org/abs/2607.00001v3).\n"
    )
    _, problems, notes = citecheck.check_notes([path], texts=lambda ident: (html(), ""))
    assert any("2601.99999 does not exist" in p for p in problems)
    assert any("v3 is pinned" in n and "v4" in n for n in notes)


# ---- the notes ----


def test_an_unversioned_link_in_a_sourced_claim_is_a_note_naming_the_latest_version(tmp_path, monkeypatch):
    problems, notes, _ = check(tmp_path, monkeypatch, note("https://arxiv.org/abs/2607.00001"))
    assert problems == []
    [pin] = [n for n in notes if "pins no version" in n]
    assert pin.startswith("n.md:3: https://arxiv.org/abs/2607.00001") and "https://arxiv.org/abs/2607.00001v4" in pin


def test_a_pinned_version_older_than_the_latest_is_a_note_once_per_link(tmp_path, monkeypatch):
    text = note("https://arxiv.org/abs/2607.00001v3") + "\nAlso [the same](https://arxiv.org/abs/2607.00001v3).\n"
    problems, notes, _ = check(tmp_path, monkeypatch, text + text.split("\n\n", 1)[1])
    assert problems == []
    older = [n for n in notes if "v3" in n and "v4" in n]
    assert len(older) == 2  # each link once (the claim's and the other), however often it repeats
    assert not any("pins no version" in n for n in notes)


def test_the_latest_version_pinned_is_quiet(tmp_path, monkeypatch):
    problems, notes, _ = check(tmp_path, monkeypatch, note("https://arxiv.org/abs/2607.00001v4"))
    assert problems == []
    assert not any("version" in n or "v4" in n for n in notes)


def test_a_version_arxiv_does_not_have_is_a_problem(tmp_path, monkeypatch):
    problems, _, _ = check(
        tmp_path, monkeypatch, note("https://arxiv.org/abs/2607.00001v9"), texts=lambda i: (None, "HTTP 404")
    )
    assert any("has no v9" in p and "v4" in p for p in problems)


def test_an_id_arxiv_does_not_have_says_only_that(tmp_path, monkeypatch):
    monkeypatch.setattr(citecheck, "state_dir", lambda *p: tmp_path)
    monkeypatch.setattr(citecheck, "_get", lambda url, timeout=20: (200, {}, atom()))
    path = tmp_path / "n.md"
    path.write_text(note("https://arxiv.org/abs/2607.00001v2"))
    _, problems, notes = citecheck.check_notes([path], texts=lambda ident: (None, "HTTP 404"))
    assert any("2607.00001 does not exist" in p for p in problems)
    assert not any("pinned" in x or "has no v" in x for x in problems + notes)


def test_an_untouched_unversioned_claim_is_counted_not_listed(tmp_path, monkeypatch):
    _, notes, _ = check(tmp_path, monkeypatch, note("https://arxiv.org/abs/2607.00001"), changed={1})
    assert not any("pins no version" in n for n in notes)
    assert any(n.startswith("n.md: 1 claims") and "1 on an unversioned arXiv link" in n for n in notes)


def test_a_pdf_or_html_link_pins_a_version_as_an_abs_link_does(tmp_path, monkeypatch):
    for url in ("https://arxiv.org/pdf/2607.00001v2.pdf", "https://arxiv.org/html/2607.00001v2"):
        _, notes, asked = check(tmp_path, monkeypatch, note(url))
        assert asked == ["2607.00001v2"] and any("v2 is pinned" in n and "v4" in n for n in notes)


# ---- the quote against the pinned version's text ----


def test_the_quote_is_read_in_the_pinned_version_and_an_unpinned_one_in_the_current(tmp_path, monkeypatch):
    _, _, asked = check(tmp_path, monkeypatch, note("https://arxiv.org/abs/2607.00001v3"))
    assert asked == ["2607.00001v3"]
    _, _, asked = check(tmp_path, monkeypatch, note("https://arxiv.org/pdf/2607.00001"))
    assert asked == ["2607.00001"]


def test_a_quote_the_revision_withdrew_still_fails_against_the_version_that_lost_it(tmp_path, monkeypatch):
    """software-discovery.md:68: a quote right in v3 and gone from v4. Pinned to v3 it passes (with a note that v4
    exists); pinned to v4 it fails."""
    v4 = (PAPERS / "latexml.html").read_text().replace("ranged from 3 % to", "ranged widely, from")

    def texts(ident):
        return (html() if ident.endswith("v3") else fulltext.from_markup(v4, f"https://arxiv.org/html/{ident}")), ""

    problems, notes, _ = check(tmp_path, monkeypatch, note("https://arxiv.org/abs/2607.00001v3"), texts=texts)
    assert problems == [] and any("v3" in n and "v4" in n for n in notes)
    problems, _, _ = check(tmp_path, monkeypatch, note("https://arxiv.org/abs/2607.00001v4"), texts=texts)
    assert any("quote not found" in p for p in problems)


class Net:
    def __init__(self, answers: dict[str, tuple[int, bytes]]):
        self.answers, self.calls = answers, []

    def __call__(self, url, headers):
        self.calls.append(url)
        status, body = self.answers.get(url, (404, b""))
        return status, {}, body


def client(tmp_path, net: Net) -> lit.Client:
    clock = [1_000_000.0]
    return lit.Client(
        tmp_path,
        get=lambda url, headers: (404, {}, ""),
        get_bytes=net,
        clock=lambda: clock[0],
        sleep=lambda s: clock.__setitem__(0, clock[0] + s),
        env={},
    )


def long_html(words: str) -> bytes:
    return f"<html><body><article><section><h2>1 Results</h2><p>{words * 700}</p></section></article></body></html>".encode()


def test_lit_reads_a_pinned_version_not_the_current_copy(tmp_path):
    """#708's finding: `dev lit read 2605.17062v1` served the current copy. Each version is fetched and cached apart."""
    net = Net(
        {
            "https://arxiv.org/html/2607.00001v1": (200, long_html("first version words ")),
            "https://arxiv.org/html/2607.00001": (200, long_html("current version words ")),
        }
    )
    c = client(tmp_path, net)
    v1, _ = c.full_text("2607.00001v1")
    now, _ = c.full_text("arXiv:2607.00001")
    assert v1 and "first version" in v1.whole() and v1.url == "https://arxiv.org/html/2607.00001v1"
    assert now and "current version" in now.whole()
    again, _ = client(tmp_path, Net({})).full_text("2607.00001v1")  # from the cache, still the pinned version
    assert again and "first version" in again.whole()


def test_a_version_lit_cannot_find_is_a_definite_none_not_the_current_copy(tmp_path):
    net = Net({"https://arxiv.org/html/2607.00001": (200, long_html("current version words "))})
    ft, why = client(tmp_path, net).full_text("2607.00001v9")
    assert ft is None and "2607.00001v9" in why
    assert all("2607.00001v9" in u for u in net.calls)


def test_metadata_lookups_use_the_bare_id_and_the_eprint_the_pinned_one():
    """S2 and the arXiv API's metadata are the paper's, whatever the version; the e-print's LaTeX is the version's."""
    assert all("2607.00001v" not in u for _, u in lit.get_urls("2607.00001v3"))
    assert lit.chase_target("arXiv:2607.00001v3") == "10.48550/arXiv.2607.00001"
    assert eprint.arxiv_id("2607.00001v3") == "2607.00001v3"
    assert eprint.arxiv_id("2607.00001") == "2607.00001"


def test_the_full_text_cache_key_of_an_unpinned_id_is_unchanged(tmp_path):
    """A text cached before #701 under the bare id is still found: pinning adds keys, it moves none."""
    net = Net({"https://arxiv.org/html/2607.00001": (200, long_html("current version words "))})
    client(tmp_path, net).full_text("2607.00001")
    [path] = (tmp_path / "fulltext").glob("*.json")
    assert json.loads(path.read_text())["url"] == "https://arxiv.org/html/2607.00001"
    assert path.stem == hashlib.sha256(b"2607.00001").hexdigest()[:32]
