"""Spot-check tdm-compliance.md section 2 quotes against page text read in a browser (#600).

The page texts were saved on 2026-11-30 from the Playwright MCP browser with
`document.body.textContent` (so collapsed FAQ answers count) and are not committed:
they are the publishers' copyrighted pages. Pass the directory that holds them.

Usage: python -I spotcheck.py <pages-dir>
Whitespace is collapsed and curly quotes are folded to straight ones before a plain
substring test; nothing else is normalised.
"""

import json
import re
import sys
from pathlib import Path

CHECKS = {
    # 2.1 Elsevier, Text and data mining FAQ
    "p600_elsevier_faq_tc.txt": [
        "Researchers may download only content available under their institution’s subscription or other entitlement",
        "there are no hard limits on the number of items that may be downloaded via our API",
        "we reserve the right to deactivate any API key if we believe usage is abusive",
        "Your API key and an extracted corpus is personal to you and should not be shared with third parties",
        "snippets of up to 200 characters surrounding and excluding the text entity matched",
        "Where snippets and/or bibliographic metadata are distributed, they should be accompanied by a DOI link",
        "Some rights reserved. This work permits academic research purposes only, distribution, and reproduction in any medium,",
        "provided the original author and source are credited.",
    ],
    # 2.1 Elsevier, API Service Agreement
    "p600_els_asa.txt": [
        "retrieve information, generate output, or make decisions, whether autonomously or semi- autonomously,",
        "including enablers such as intelligent agents and multi-agents systems; Model Context Protocol (MCP) systems;",
        "orchestration layers, proxies, caching layers,",
        "in combination with an AI System subject to the below conditions.",
        "is used in a closed hosted (enterprise-grade) environment solely for the individual scholarly or research use by the Authorized User",
        "does not train the algorithm of an external AI System;",
        "does not share with and/or enable a third party access to the Elsevier content, or any part thereof;",
        "does not create any derivative work and/or service based on the API Service",
        "You will avoid excessive and unnecessary use of the API Service that may cause a performance degradation",
        "You will promptly and permanently delete all copies (including back-up copies)",
    ],
    # 2.2 Springer Nature, Text and data mining
    "p600_sn_tdm.txt": [
        "For subscribed journals and books, Springer Nature grants researchers text and data mining rights via their institutions",
        "provided the purpose is non-commercial research",
        "may include text and data mining rights in all new and renewed Journal and ebook subscription agreements",
        "An API key can be requested for researchers who want to use Springer Nature’s TDM APIs.",
        "TDM requirements from non-subscribers for pay-walled content are treated on a case-by-case basis.",
        "They are requested to limit this to 1 request per second.",
        "store content on a secure internal server without access for third parties and only for the duration of the TDM project.",
    ],
    # 2.2 Springer Nature, Additional terms for API users
    "p600_sn_api.txt": [
        "You must stay within the specified rate limits for each API",
        "adding multiple accounts or keys",
        "to a server only accessible to you",
        "your institution, and other users at your institution who are “Authorized Users”",
        "(an “Internal Server”)",
        "to the duration of the TDM project",
        "(ii) allow a third party to access or use any TDM Materials",
        "(iii) perform TDM for a third party",
        "or (iv) store, or permit storage of, any content or TDM Materials on any server other than an Internal Server.",
        "you shall destroy any copies of content",
        "the data and information which is the result of any TDM",
        "excluding, however, any full-text duplication in whole or in part of the content on which the TDM is performed",
        "You may make the TDM Output available to third parties, for noncommercial use only",
    ],
    # 2.4 IEEE Xplore API Terms of Use
    "p600_ieee_api.txt": [
        "Access to the IEEE Xplore API is limited to current IEEE customers unless the requesting Licensee agrees to a",
        "specifc license in addition to these terms of use.",
        "non-commercial educational, research, or scientific activities within the Licensee's educational institution",
        "You must keep your API Keys confidential and not share them with any third party",
        "limited to the number of calls per minute, hour, day, etc.",
        "you shall not retain or store any Content for any reason once the License or these Terms are terminated",
        "you may only present the Content in response to an individual query",
        "you shall not distribute the Content in a form that is harvestable by humans or machines",
        "you shall not use any robot, spider, site search/retrieval application",
        "This prohibition includes, but is not limited to, the following actions",
        "if conducted without the express prior written consent of IEEE",
        "Uploading, transmitting, or otherwise providing Content to any AI system",
        ", Machine Learning system, or Large Language Model for training or incorporation into their datasets;",
        "Using Content as a source, training set, or benchmark for any AI system",
        "any and all proprietary content, data, information, or materials owned or controlled by IEEE that is the subject of this Agreement",
    ],
    # 2.6 Taylor & Francis, Text and Data Mining
    "p600_tf_tdm.txt": [
        "If you or your institution subscribes to content from Taylor & Francis",
        "without any additional charge, provided this is on a non-commercial basis.",
        "advising on your organisational affiliation (if any) and with a brief overview of your planned TDM activity.",
        "adhere to the terms and conditions outlined in the",
    ],
    # 2.7 Crossref, Text and data mining (page title now "Accessing full texts")
    "p600_crossref.txt": [
        "the license under which content can be used",
        "might need a subscription or a login",
        "you might need to accept a text and data mining license",
        "are at the discretion of the Crossref member and are not controlled by Crossref",
        "does not guarantee access",
        "Rate limits may apply to websites on which the full text is hosted",
    ],
}

# New sources read for #600 (quotes added to sections 2.5, 2.6 and 8.3). The two licences are PDFs,
# extracted with `pdftotext -layout` (poppler); a quote that runs across a line break is matched
# after whitespace is collapsed.
NEW = {
    # ACM Open License Agreement 2026-2028 (CDL, redacted), cdlib.org PDF
    "acm_open.txt": [
        "persons affiliated with the Members as full-time and part-time students, faculty, registered users or",
        "It is ACM’s intention to transition to a fully Open Access publication model as from January 1, 2026.",
        "All other articles made Open Access in the historical archive may not be deemed to be perpetually Open Access.",
        "the non-exclusive right to search, browse, view, print, copy, and download the Licensed Materials for research, teaching, private study",
        "In the event of any conflict between the ACM Publications Policies or other online terms and this Agreement, the terms of this Agreement shall prevail.",
        "For the avoidance of doubt, Authorized Users are not party to this Agreement.",
        "Authorized Users may use the Licensed Materials to perform and engage in text and/or data mining activities for academic research, scholarship, and other educational purposes",
        "so long as the purpose is not to create a product for use by third parties that would substitute for the Licensed Materials",
        "ACM shall provide this access without any additional fees.",
        "shall be able to conduct TDM by An API provided by ACM or a mutually agreed third-party provider.",
        "there will be no rate or volume limits placed on TDM by ACM unless there has been evidence of disruption of ACM’s normal services",
        "may be retained by Authorized Users throughout the full lifecycle of the TDM project, including for publication",
        "Requests for TDM access should be directed to",
        "the right to use, with appropriate credit, figures, tables and brief excerpts from the Licensed Materials",
        "Beginning in 2026, all articles published by the ACM will be made available under open-access terms, governed by applicable Creative Commons (CC) licenses.",
        "ACM reserves the right to suspend or terminate this Agreement if systematic downloading of the DL or if any significant usage resulting from the use of robots, web crawlers, scrapers or other such tool is discovered.",
    ],
    # STM sample TDM licence, readable summary (2013), linked from T&F's TDM page via STM's page
    "stm_summary.txt": [
        "they do not use automated methods of crawling, scraping, extracting, searching or indexing the subscribed Content at the Publisher’s site",
        "they only store electronic copies of the subscribed Content needed for their TDM project and they delete all copies of the Content when the projects ends",
        "they do not systematically reproduce the subscribed Content or redistribute it to third parties",
        "limited at any single moment to an Output of no more than 150 characters or 15 words or 1 sentence.",
    ],
    # STM sample TDM licence clause (2013)
    "stm_clause.txt": [
        "it should be accompanied by a DOI link that points back to the individual full text item of subscribed Content.",
        "shorter than 150 characters or 15 words or 1 complete sentence",
        "allow a third party to harvest any TDM Output to an internal server;",
        "The Publisher may require the Licensee and Authorised Users to adhere to scheduling and staggering over time any TDM activities",
    ],
    # CORE Terms & Conditions, core.ac.uk/terms
    "p600_core_terms.txt": [
        "we had lawful access to all materials which were publicly available without circumventing any technical measures, including access control mechanisms or instructions such as those expressed in robots.txt files.",
        "The dataset is in no way intended for the purposes of reading the original publications, but for machine processing only.",
        "unauthorised extraction, scraping, or acquisition of CORE data through channels not intended for its distribution constitutes a violation of CORE’s Terms of Use and is strictly prohibited.",
        "While you need to obtain a licence to use other CORE datasets as well as the CORE API, many of our users are eligible for a free licence.",
        "If you are intending to use CORE as part of a research project(s) then, unless you are a Supporting or a Sustaining Member, you should contact us to obtain a licence.",
    ],
    # Figshare Terms & Conditions, figshare.com/terms
    "p600_figshare_terms.txt": [
        "nothing in these Terms transfers or grants you any licence or right in respect of that Published Content, but without prejudice to any licence or right granted to you by the relevant rightsholder",
        "the Service is provided only for your personal, non-commercial research purposes, at all times subject to these Terms.",
        "attempt to bypass any measure intended to prevent or restrict non-authorized use, make use of any means of access not made available for that purpose",
        "use any manual or automated means, including robots, scripts, or spiders to access, monitor, crawl, scrape, spider or mine (and for clarity, TDM rights are hereby explicitly reserved), or as (or to create) an input for or otherwise in connection with machine learning, model training or artificial intelligence-related methods or technologies, except those expressly authorized for you by Figshare in advance in writing.",
        "These Terms were last updated in November 2025.",
    ],
}
# Added after the PR #748 review (round 1).
ROUND2 = {
    "acm_open.txt": [
        "The Licensed Materials shall not be made available to anyone who is not an Authorized User except as provided for elsewhere in this Agreement.",
        "minimal, insubstantial amounts",
        "systematic downloading of the DL",
        "any significant usage resulting from the use of robots",
    ],
    "stm_clause.txt": [
        "reproduce extracts and quotations from TDM Output as part of original works of authorship, eg research reports, research papers and research articles.",
        "query-dependent text",
        "on an externally facing server or website",
        "In the case of Text and Data Mining at Publisher’s site",
        "use any robots, spiders, crawlers or other automated downloading programs, algorithms or devices to continuously and automatically search, scrape, extract, deep link, index or disrupt the working of the subscribe Content",
    ],
    "stm_summary.txt": ["in response to a Search Query"],
    "p600_tf_tdm.txt": [
        "to perform extensive automated searches of content on our platform",
        "TDM activity on content available on our platform",
        "If you are planning to carry out TDM activity, we recommend that you contact us to ensure we can provide any access and support you may require.",
        "you should contact us",
    ],
    "p600_tf_ai.txt": [
        "Protecting content from unauthorized access or use",
        "Limiting the reproduction of verbatim text",
    ],
    "p600_figshare_terms.txt": ["Without prejudice to any Published Content Licence"],
}
CHECKS.update(NEW)
for _name, _quotes in ROUND2.items():
    CHECKS.setdefault(_name, []).extend(_quotes)

# Terms whose absence sections 2.5 and 2.6 report.
_AI = r"artificial|intelligen|machine learning|language model|\bLLM\b|\bAI\b(?! Enabled)"
ABSENT = {"acm_open.txt": _AI, "stm_clause.txt": _AI, "stm_summary.txt": _AI, "p600_tf_tdm.txt": _AI}


def norm(s: str) -> str:
    # The STM PDFs render a hyphen as "-" + soft hyphen + U+2010 ("query-­‐dependent").
    s = s.replace("-­‐", "-")
    for a, b in (
        ("’", "'"),
        ("‘", "'"),
        ("“", '"'),
        ("”", '"'),
        (" ", " "),
        ("­", ""),
        ("‐", "-"),
    ):
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s).strip()


def main(pages: Path) -> int:
    found = total = 0
    for name, quotes in CHECKS.items():
        raw = (pages / name).read_text()
        if raw.startswith('"'):
            raw = json.loads(raw)  # Playwright saves an evaluate result as a JSON string
        text = norm(raw)
        hits = sum(norm(q) in text for q in quotes)
        for q in quotes:
            if norm(q) not in text:
                print(f"MISSING {name}: {q}")
        print(f"{name}: {hits}/{len(quotes)} quotes found ({len(text.split())} words)")
        found += hits
        total += len(quotes)
    print(f"TOTAL: {found}/{total} quotes found on {len(CHECKS)} pages")
    absent_ok = True
    for name, pat in ABSENT.items():
        hits = re.findall(pat, norm((pages / name).read_text()), re.I)
        print(f"{name}: {len(hits)} match(es) of /{pat}/ {hits}")
        absent_ok = absent_ok and not hits
    return 0 if found == total and absent_ok else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
