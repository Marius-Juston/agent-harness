"""`dev lit read` and copies a site refuses (#712, tdm-compliance.md section 8): a 403 or 202 is named as refused, for
a person to read in their own browser, and never asked again by any route; a figshare copy is read through figshare's
API, which names an embargo. No network: every answer is scripted here."""

import json
import urllib.parse
from pathlib import Path

import pytest

from devkit import lit, oa
from tests.test_fulltext import pdf_bytes
from tests.test_lit import OA
from tests.test_lit_reach import PAPER_LINES, client, record

ITEM = "https://figshare.com/articles/journal_contribution/The_employment_effects_of_minimum_wage_hikes/30137704"
API = "https://api.figshare.com/v2/articles/30137704"
# Trimmed from api.figshare.com/v2/articles/30137704 as it answered on 2026-11-30: an embargoed item has no `files`.
EMBARGOED = {"id": 30137704, "is_embargoed": True, "embargo_date": "2027-01-16", "embargo_type": "file",
             "embargo_title": "File(s) under embargo", "is_public": True, "version": 1,
             "license": {"value": 230, "name": "CC BY-NC", "url": "https://creativecommons.org/licenses/by-nc/4.0/"}}  # fmt: skip
# Shaped like api.figshare.com/v2/articles/20624859 (2026-11-30): its one file is the accepted manuscript's PDF.
FILE = "https://ndownloader.figshare.com/files/72073348"
OPEN = {"id": 20624859, "is_embargoed": False, "embargo_date": None, "download_disabled": False,
        "files": [{"id": 1, "name": "data.zip", "is_link_only": True, "download_url": "https://elsewhere.example.org/d"},
                  {"id": 3, "name": "mirror.pdf", "is_link_only": False, "mimetype": "application/pdf",
                   "download_url": "https://elsewhere.example.org/mirror.pdf"},
                  {"id": 4, "name": "link.pdf", "is_link_only": True, "mimetype": "application/pdf",
                   "download_url": "https://ndownloader.figshare.com/files/9"},
                  {"id": 2, "name": "data.csv", "is_link_only": False, "mimetype": "text/csv",
                   "download_url": "https://ndownloader.figshare.com/files/72073347"},
                  {"id": 72073348, "name": "aam.pdf", "is_link_only": False, "mimetype": "application/pdf",
                   "download_url": FILE}]}  # fmt: skip


def buckets(c: lit.Client) -> list[str]:
    asked: list[str] = []
    take = c.bucket.acquire
    c.bucket.acquire = lambda source, keyed=False: (asked.append(source), take(source, keyed))[1]
    return asked


# ---- a refusal ----


@pytest.mark.parametrize("code", [403, 202])
def test_a_403_or_202_is_named_refused_for_a_person_and_never_asked_again(tmp_path, code):
    page = "https://journal.example.org/doi/pdf/10.1000/r"
    c, calls = client(tmp_path, {OA: (200, record("10.1000/r", oa_url=page)), page: (code, "<p>Just a moment</p>")})
    ft, why = c.full_text("10.1000/r")
    assert ft is None
    assert f"{page}: refused by the site (HTTP {code}); a person may read it in their own browser" in why
    assert calls.count(page) == 1  # no retry, not even the one a transient answer gets
    assert [u for u in calls if urllib.parse.urlsplit(u).hostname == "journal.example.org"] == [page]
    assert c.full_text("10.1000/r") == (None, why) and calls.count(page) == 1  # cached as a definite answer


def test_a_refused_landing_page_is_not_reached_by_another_route_in_the_same_read(tmp_path):
    """The same URL named again (here by Unpaywall after the record's own link) is not fetched a second time."""
    page = "https://journal.example.org/doi/10.1000/u"
    unpaywall = {"best_oa_location": {"url": page}, "oa_locations": [{"url": page}]}
    answers = {OA: (200, record("10.1000/u", oa_url=page)), "https://api.unpaywall.org/": (200, json.dumps(unpaywall)),
               page: (403, "")}  # fmt: skip
    c, calls = client(tmp_path, answers, env={oa.CONTACT_ENV: "team@example.org"})
    ft, why = c.full_text("10.1000/u")
    assert ft is None and "refused by the site (HTTP 403)" in why and calls.count(page) == 1


# ---- figshare through its API ----


@pytest.mark.parametrize(
    ("url", "item"),
    [
        (ITEM, "30137704"),
        (ITEM + "/2", "30137704"),
        ("https://sage.figshare.com/articles/journal_contribution/A_title/12345678/1", "12345678"),
        ("https://figshare.com/articles/An_old_style_slug/987654", "987654"),
        ("https://figshare.com/collections/A_collection/4751846", ""),
        ("https://figshare.com/articles/journal_contribution/No_id", ""),
    ],
)
def test_a_figshare_item_page_names_its_id(url, item):
    assert oa.figshare_item(url) == item


def test_figshare_hosts_go_to_the_api_bucket_and_other_hosts_do_not():
    assert oa.text_source(ITEM) == ("figshare", API)
    assert oa.text_source("https://sage.figshare.com/articles/x/y/12/1") == ("figshare", oa.FIGSHARE_API + "12")
    assert oa.text_source("https://notfigshare.com/articles/x/y/12") == (
        "fulltext",
        "https://notfigshare.com/articles/x/y/12",
    )
    assert oa.LOCATOR_RATES["figshare"] == (1.0, 1.0)  # docs.figshare.com: at most one request per second


def test_an_embargoed_figshare_item_names_its_date_and_fetches_nothing_else(tmp_path):
    c, calls = client(tmp_path, {OA: (200, record("10.1080/x", oa_url=ITEM)), API: (200, json.dumps(EMBARGOED))})
    asked = buckets(c)
    ft, why = c.full_text("10.1080/x")
    assert ft is None and f"{API}: embargoed until 2027-01-16" in why
    assert [u for u in calls if "figshare" in u] == [API]  # never the item page itself
    assert "figshare" in asked


def test_an_open_figshare_item_is_read_from_its_pdf_through_the_figshare_bucket(tmp_path):
    item = "https://sage.figshare.com/articles/journal_contribution/A_title/20624859/1"
    api = oa.FIGSHARE_API + "20624859"
    answers = {OA: (200, record("10.1000/o", oa_url=item)), api: (200, json.dumps(OPEN)),
               FILE: (200, pdf_bytes(PAPER_LINES))}  # fmt: skip
    c, calls = client(tmp_path, answers)
    asked = buckets(c)
    ft, why = c.full_text("10.1000/o")
    assert ft and why == "" and ft.kind == "pdf" and ft.url == FILE
    assert [u for u in calls if "figshare" in u] == [api, FILE]  # the PDF before the CSV; the link-only file never
    assert asked.count("figshare") == 2


def test_a_figshare_page_that_is_not_an_item_is_never_fetched(tmp_path):
    page = "https://figshare.com/collections/A_collection/4751846"
    c, calls = client(tmp_path, {OA: (200, record("10.1000/c", oa_url=page))})
    ft, why = c.full_text("10.1000/c")
    assert ft is None and f"{page}: a figshare page that is not an item" in why and page not in calls


def test_a_figshare_record_that_does_not_parse_is_named(tmp_path):
    c, _ = client(tmp_path, {OA: (200, record("10.1000/q", oa_url=ITEM)), API: (200, "<html>maintenance</html>")})
    ft, why = c.full_text("10.1000/q")
    assert ft is None and f"{API}: unreadable figshare record" in why


def test_only_files_figshare_holds_and_serves_itself_are_kept_pdf_first():
    """An off-host URL that is not link-only, and a figshare URL that is link-only, are each dropped on their own."""
    assert oa.parse_figshare(json.dumps(OPEN)) == ("", [FILE, "https://ndownloader.figshare.com/files/72073347"])


@pytest.mark.parametrize("date", [None, "", "soon", "2027-01-16; see https://x.example.org", "x" * 5000, 20270116])
def test_an_embargo_without_a_well_formed_date_still_says_embargoed_and_echoes_nothing_else(date):
    assert oa.parse_figshare(json.dumps({"is_embargoed": True, "embargo_date": date})) == ("an unstated date", [])


# ---- the agents' rule ----


@pytest.mark.parametrize("rel", ["agents/researcher.md", "skills/research/SKILL.md"])
def test_the_researcher_and_the_research_skill_never_open_a_refused_copy_by_another_client(rel):
    """#712: a researcher opened an SSRN page in the Playwright browser after SSRN refused dev lit. The rule names the
    words dev lit prints, every client, and the owner as the one who reads it."""
    text = " ".join((Path(__file__).parents[1] / "plugins/harness-ops" / rel).read_text().split())
    at = text.index('"refused by the site"')
    rule = text[max(at - 80, 0) : at + 200]
    assert '"refused by the site"' in rule and "never" in rule.lower()
    assert all(w in rule for w in ("Playwright MCP", "WebFetch", "any client", "URL", "owner"))
    _, why, _ = oa.read_copy(lambda src, url: (403, b""), "fulltext", "https://x.example.org/p", "", lambda url: None)
    assert "refused by the site" in why


@pytest.mark.parametrize(
    "rule",
    [
        "Wikipedia only to orient",
        "Report a `note:` (skipped source) that matters",
        "Never invent** a source, author, venue, year or number",
    ],
)
def test_a_word_budget_trim_keeps_the_researchers_source_rules(rule):
    """#712 review: a trim to fit researcher.md's word budget deleted these three rules, stated nowhere else."""
    text = " ".join((Path(__file__).parents[1] / "plugins/harness-ops/agents/researcher.md").read_text().split())
    assert rule in text
