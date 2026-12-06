"""The scholarly sources, offline: each fetcher reads a recorded reply (tests/data)."""

import json
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from keeptabs.fetchers import DEFAULT_FETCHERS, Response
from keeptabs.scholarly import (
    fetch_crossref,
    fetch_europepmc,
    fetch_openalex,
    fetch_pubmed,
)
from keeptabs.spec import SOURCE_KINDS, normalize_spec, target_field

DATA = Path(__file__).parent / "data"
TODAY = date(2026, 12, 6)


def _web(routes):
    """An ``http_get`` serving recorded files by URL fragment; records the URLs."""

    def get(url, **kwargs):
        get.urls.append(url)
        for fragment, name in routes.items():
            if fragment in url:
                return Response(200, (DATA / name).read_bytes())
        raise AssertionError(f"unexpected request: {url}")

    get.urls = []
    return get


def _query(url):
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


def _source(kind, target, **extra):
    return {"id": kind, "kind": kind, "target": target, "max_items": 50, **extra}


def test_the_kinds_are_registered_with_their_target_field():
    for kind in ("openalex", "crossref", "pubmed", "europepmc"):
        assert kind in DEFAULT_FETCHERS and kind in SOURCE_KINDS
    assert target_field("openalex") == "filter" and target_field("pubmed") == "query"


def test_a_spec_may_use_the_new_kinds():
    spec = normalize_spec(
        {
            "id": "w",
            "title": "W",
            "sources": [
                {"kind": "openalex", "filter": "primary_topic.id:T11309"},
                {"kind": "europepmc", "query": '"music therapy"'},
            ],
        }
    )
    assert [s["kind"] for s in spec["sources"]] == ["openalex", "europepmc"]


def test_openalex_reads_works_and_keeps_a_day_cursor():
    web = _web({"api.openalex.org": "openalex_works.json"})
    items, state = fetch_openalex(
        _source("openalex", "primary_topic.id:T11309"),
        state={},
        http_get=web,
        env={},
        today=lambda: TODAY,
    )
    assert len(items) == 2 and state == {"since": "2026-12-06"}
    first = items[0]
    assert first["url"].startswith("https://doi.org/") and first["guid"].startswith("https://openalex.org/W")
    assert first["published"] and first["title"]
    query = _query(web.urls[0])
    assert query["filter"] == "primary_topic.id:T11309,to_publication_date:2026-12-06"  # no lower bound on the first fetch
    assert "api_key" not in query and "mailto" not in query
    # the next fetch asks from the day before the last one, with the key from the environment
    _, again = fetch_openalex(
        _source("openalex", "primary_topic.id:T11309"),
        state=state,
        http_get=web,
        env={"OPENALEX_API_KEY": "k", "OPENALEX_MAILTO": "me@example.org"},
        today=lambda: TODAY,
    )
    second = _query(web.urls[-1])
    assert "from_publication_date:2026-11-22" in second["filter"]  # a fortnight of overlap
    assert second["api_key"] == "k" and second["mailto"] == "me@example.org"
    assert again == {"since": "2026-12-06"}


def test_openalex_abstract_is_rebuilt_from_the_inverted_index():
    page = {
        "results": [
            {
                "id": "https://openalex.org/W1",
                "display_name": "T",
                "abstract_inverted_index": {"world": [1], "Hello": [0]},
            }
        ],
        "meta": {},
    }
    web = lambda url, **kw: Response(200, json.dumps(page).encode())  # noqa: E731
    (item,), _ = fetch_openalex(
        _source("openalex", "x"), state={}, http_get=web, env={}, today=lambda: TODAY
    )
    assert item["summary"] == "Hello world" and item["url"] == "https://openalex.org/W1"


def test_openalex_pages_with_the_cursor_until_max_items():
    pages = iter(
        [
            {"results": [{"id": f"https://openalex.org/W{i}", "display_name": "t"} for i in (1, 2)], "meta": {"next_cursor": "c2"}},
            {"results": [{"id": "https://openalex.org/W3", "display_name": "t"}], "meta": {"next_cursor": None}},
        ]
    )
    seen = []

    def web(url, **kw):
        seen.append(_query(url)["cursor"])
        return Response(200, json.dumps(next(pages)).encode())

    items, _ = fetch_openalex(
        _source("openalex", "x"), state={}, http_get=web, env={}, today=lambda: TODAY
    )
    assert [i["guid"][-2:] for i in items] == ["W1", "W2", "W3"] and seen == ["*", "c2"]
    capped, _ = fetch_openalex(
        _source("openalex", "x", max_items=2), state={}, http_get=lambda u, **k: Response(200, json.dumps({"results": [{"id": "https://openalex.org/W1", "display_name": "t"}] * 2, "meta": {"next_cursor": "c"}}).encode()), env={}, today=lambda: TODAY
    )
    assert len(capped) == 2


def test_crossref_reads_works_by_index_date():
    web = _web({"api.crossref.org": "crossref_works.json"})
    src = _source("crossref", "container-title:Computer Music Journal")
    items, state = fetch_crossref(src, state={}, http_get=web, env={}, today=lambda: TODAY)
    assert len(items) == 2 and state == {"since": "2026-12-06"}
    assert items[0]["url"] == "https://doi.org/10.2307/3679529"
    assert items[0]["title"] == "A Tutorial on Digital Sound Synthesis Techniques"
    assert items[0]["published"] == "1983" and items[0]["author"] == "Giovanni de Poli"
    assert items[0]["extra"]["venue"] == "Computer Music Journal"
    fetch_crossref(src, state=state, http_get=web, env={"CROSSREF_MAILTO": "me@example.org"}, today=lambda: TODAY)
    query = _query(web.urls[-1])
    assert query["filter"].endswith("from-created-date:2026-12-05") and query["sort"] == "created"
    assert query["mailto"] == "me@example.org" 


def test_pubmed_searches_by_entry_date_then_summarises():
    web = _web({"esearch.fcgi": "pubmed_esearch.json", "esummary.fcgi": "pubmed_esummary.json"})
    src = _source("pubmed", '"music therapy"[Title/Abstract]')
    items, state = fetch_pubmed(src, state={}, http_get=web, env={}, today=lambda: TODAY)
    assert [i["guid"] for i in items] == ["pmid:43138911", "pmid:43138796"]
    assert items[0]["url"].startswith("https://doi.org/10.1016/")  # the DOI, so it matches other sources
    assert items[0]["published"] == "2026-12-02"
    assert items[0]["extra"]["doi"] and items[0]["author"].startswith("Epstein S")
    assert state == {"since": "2026-12-06"}
    assert "[edat]" not in _query(web.urls[0])["term"]
    fetch_pubmed(src, state=state, http_get=web, env={"NCBI_API_KEY": "k"}, today=lambda: TODAY)
    search = _query(web.urls[2])
    assert '"2026/12/05"[edat]' in search["term"] and search["api_key"] == "k"


def test_pubmed_with_no_hits_makes_no_summary_call():
    web = lambda url, **kw: Response(200, b'{"esearchresult": {"idlist": []}}')  # noqa: E731
    items, state = fetch_pubmed(_source("pubmed", "x"), state={}, http_get=web, env={}, today=lambda: TODAY)
    assert items == [] and state == {"since": "2026-12-06"}


def test_europepmc_reads_core_records():
    web = _web({"europepmc/webservices": "europepmc_search.json"})
    src = _source("europepmc", '"music therapy"', max_items=2)
    items, state = fetch_europepmc(src, state={}, http_get=web, env={}, today=lambda: TODAY)
    assert len(items) == 2 and state == {"since": "2026-12-06"}
    assert items[0]["url"].startswith("https://doi.org/10.1016/") and items[0]["guid"] == "MED:43138911"
    assert items[0]["summary"].startswith("Individual music therapy")
    fetch_europepmc(src, state=state, http_get=web, env={}, today=lambda: TODAY)
    assert "FIRST_IDATE:[2026-12-05 TO *]" in _query(web.urls[-1])["query"]


def test_replies_are_stripped_of_markup():
    page = {"message": {"items": [{"DOI": "10.1/x", "URL": "https://doi.org/10.1/x", "title": ["<i>Hi</i> <script>alert(1)</script>"], "abstract": "<jats:p>Para &amp; more</jats:p>"}]}}
    web = lambda url, **kw: Response(200, json.dumps(page).encode())  # noqa: E731
    (item,), _ = fetch_crossref(_source("crossref", "x"), state={}, http_get=web, env={}, today=lambda: TODAY)
    assert "<" not in item["title"] and "<" not in item["summary"]
    assert item["summary"] == "Para & more"


def test_a_normalized_spec_source_runs_through_the_default_fetcher():
    spec = normalize_spec(
        {
            "id": "w",
            "title": "W",
            "sources": [{"kind": "pubmed", "query": '"music therapy"'}],
        }
    )
    web = _web({"esearch.fcgi": "pubmed_esearch.json", "esummary.fcgi": "pubmed_esummary.json"})
    (source,) = spec["sources"]
    items, _ = DEFAULT_FETCHERS["pubmed"](source, state={}, http_get=web)
    assert len(items) == 2 and "music+therapy" in web.urls[0].replace("%22", "").replace("%20", "+")


def test_a_non_200_reply_names_the_host_and_never_the_url_or_key():
    web = lambda url, **kw: Response(429, b"<html>slow down</html>", {"retry-after": "30"})  # noqa: E731
    with pytest.raises(RuntimeError) as caught:
        fetch_openalex(
            _source("openalex", "x"), state={}, http_get=web, env={"OPENALEX_API_KEY": "SECRETKEY"}, today=lambda: TODAY
        )
    message = str(caught.value)
    assert "429" in message and "api.openalex.org" in message and "30" in message
    assert "SECRETKEY" not in message


def test_a_dated_fetch_takes_more_than_max_items_so_the_cursor_loses_nothing():
    web = _web({"api.crossref.org": "crossref_works.json"})
    fetch_crossref(_source("crossref", "x", max_items=5), state={"since": "2026-12-01"}, http_get=web, env={}, today=lambda: TODAY)
    assert int(_query(web.urls[0])["rows"]) > 5


def test_an_unreadable_cursor_restarts_instead_of_failing_forever():
    web = _web({"api.crossref.org": "crossref_works.json"})
    items, state = fetch_crossref(_source("crossref", "x"), state={"since": "garbage"}, http_get=web, env={}, today=lambda: TODAY)
    assert items and state == {"since": "2026-12-06"} and "from-created-date" not in web.urls[0]


def test_malformed_records_are_skipped_not_fatal():
    ox = {"results": [{"display_name": "no id"}, {"id": "https://openalex.org/W9", "display_name": "ok"}], "meta": {}}
    items, _ = fetch_openalex(_source("openalex", "x"), state={}, http_get=lambda u, **k: Response(200, json.dumps(ox).encode()), env={}, today=lambda: TODAY)
    assert [i["guid"] for i in items] == ["https://openalex.org/W9"]
    ep = {"resultList": {"result": [{"title": "no id"}, {"id": "1", "source": "MED", "title": "ok"}]}}
    items, _ = fetch_europepmc(_source("europepmc", "x"), state={}, http_get=lambda u, **k: Response(200, json.dumps(ep).encode()), env={}, today=lambda: TODAY)
    assert [i["guid"] for i in items] == ["MED:1"]
    cr = {"message": {"items": [{"DOI": "10.1/X", "title": ["t"], "issued": {"date-parts": [[2020, None]]}}]}}
    (item,), _ = fetch_crossref(_source("crossref", "x"), state={}, http_get=lambda u, **k: Response(200, json.dumps(cr).encode()), env={}, today=lambda: TODAY)
    assert item["published"] == "2020" and item["url"] == "https://doi.org/10.1/x"


def test_a_repeated_cursor_ends_paging():
    page = {"results": [{"id": "https://openalex.org/W1", "display_name": "t"}], "meta": {"next_cursor": "*"}}
    items, _ = fetch_openalex(_source("openalex", "x"), state={}, http_get=lambda u, **k: Response(200, json.dumps(page).encode()), env={}, today=lambda: TODAY)
    assert len(items) == 1
