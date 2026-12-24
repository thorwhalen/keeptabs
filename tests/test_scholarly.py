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
    assert len(items) == 2 and state["since"] == "2026-12-06"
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
    assert again["since"] == "2026-12-06"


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


# ---- EPO Open Patent Services (fixtures written from the OPS documentation, never recorded live)

KEY, SECRET = "ops-test-key-123", "ops-test-secret-456"
OPS_ENV = {"EPO_OPS_KEY": KEY, "EPO_OPS_SECRET": SECRET}


def _ops_web(search="epo_ops_search.json", *, token_status=200, search_status=200):
    """An ``http_get`` for OPS: the token call and the search call, both recorded."""
    calls = []

    def get(url, **kwargs):
        calls.append({"url": url, **kwargs})
        if "accesstoken" in url:
            body = (DATA / "epo_ops_token.json").read_bytes() if token_status == 200 else b"{}"
            return Response(token_status, body)
        if callable(search):
            return Response(search_status, search(url))
        return Response(search_status, (DATA / search).read_bytes() if search_status == 200 else b"{}")

    get.calls = calls
    return get


def test_epo_ops_is_registered_with_its_target_field():
    assert "epo_ops" in DEFAULT_FETCHERS and "epo_ops" in SOURCE_KINDS
    assert target_field("epo_ops") == "query"


def test_epo_ops_reads_the_search_reply():
    from keeptabs.scholarly import fetch_epo_ops

    web = _ops_web()
    items, state = fetch_epo_ops(
        _source("epo_ops", "ta=(music and synthesis)"), state={}, http_get=web, env=OPS_ENV, today=lambda: TODAY
    )
    assert [i["guid"] for i in items] == ["ops:EP4400001A1", "ops:WO2026123456A2"]
    first, second = items
    assert first["title"] == "Method of real-time sound synthesis with a neural network"  # english, markup stripped
    assert first["published"] == "2026-12-03"
    assert first["author"] == "ACME AUDIO GMBH, SYNTH LABS LTD"  # the epodoc names, once each
    assert first["summary"] == "A neural network generates audio frames. Latency is below ten milliseconds."
    assert _query(first["url"]) == {"q": "pn=EP4400001A1"}
    # OPS's JSON collapses one-element collections: the second document holds objects, not lists
    assert (second["title"], second["published"], second["author"]) == ("Music generation apparatus", "2026-11-26", "TUNE INC")
    assert state == {"since": "2026-12-06"}


def test_epo_ops_sends_credentials_to_the_token_call_only():
    from keeptabs.scholarly import fetch_epo_ops

    web = _ops_web()
    fetch_epo_ops(_source("epo_ops", "ta=music"), state={}, http_get=web, env=OPS_ENV, today=lambda: TODAY)
    token_call, search_call = web.calls
    assert token_call["data"] == b"grant_type=client_credentials"
    import base64

    assert token_call["headers"]["Authorization"] == "Basic " + base64.b64encode(f"{KEY}:{SECRET}".encode()).decode()
    assert search_call["headers"]["Authorization"] == "Bearer TEST-TOKEN-NOT-REAL"
    assert "data" not in search_call
    assert KEY not in search_call["url"] and SECRET not in search_call["url"]


def test_epo_ops_asks_for_what_is_new_and_pages_through_the_results(monkeypatch):
    from keeptabs import scholarly
    from keeptabs.scholarly import fetch_epo_ops

    full = json.loads((DATA / "epo_ops_search.json").read_text())
    search = full["ops:world-patent-data"]["ops:biblio-search"]
    docs = search["ops:search-result"]["exchange-documents"]

    def page(url):
        start = int(_query(url)["Range"].split("-")[0])
        search["ops:search-result"]["exchange-documents"] = [docs[start - 1]]
        return json.dumps(full).encode()

    monkeypatch.setattr(scholarly, "EPO_OPS_MAX_RANGE", 1)
    web = _ops_web(page)
    items, _ = fetch_epo_ops(
        _source("epo_ops", "ta=music"), state={"since": "2026-12-04"}, http_get=web, env=OPS_ENV, today=lambda: TODAY
    )
    assert len(items) == 2
    queries = [_query(c["url"]) for c in web.calls[1:]]
    assert [q["Range"] for q in queries] == ["1-1", "2-2"]
    assert queries[0]["q"] == "(ta=music) and pd>=20261203"  # a day of overlap


def test_epo_ops_without_credentials_says_what_to_set():
    from keeptabs.scholarly import fetch_epo_ops

    web = _ops_web()
    with pytest.raises(RuntimeError, match="EPO_OPS_KEY and EPO_OPS_SECRET"):
        fetch_epo_ops(_source("epo_ops", "ta=music"), state={}, http_get=web, env={}, today=lambda: TODAY)
    assert web.calls == []  # nothing was sent


@pytest.mark.parametrize("kwargs", [{"token_status": 401}, {"search_status": 403}])
def test_epo_ops_errors_name_the_host_and_never_a_secret(kwargs):
    from keeptabs.scholarly import fetch_epo_ops

    with pytest.raises(RuntimeError) as error:
        fetch_epo_ops(
            _source("epo_ops", "ta=music"), state={}, http_get=_ops_web(**kwargs), env=OPS_ENV, today=lambda: TODAY
        )
    text = str(error.value)
    assert "ops.epo.org" in text and KEY not in text and SECRET not in text


def test_kinds_other_than_epo_ops_never_pass_the_new_arguments():
    from keeptabs.scholarly import fetch_europepmc, fetch_pubmed

    seen = []

    def strict(url):  # an http_get that predates headers= and data=: any extra argument is a TypeError
        seen.append(url)
        name = "europepmc_search.json" if "europepmc" in url else "pubmed_esearch.json" if "esearch" in url else "pubmed_esummary.json"
        return Response(200, (DATA / name).read_bytes())

    fetch_europepmc(_source("europepmc", "x"), state={}, http_get=strict, today=lambda: TODAY)
    fetch_pubmed(_source("pubmed", "x"), state={}, http_get=strict, today=lambda: TODAY)
    assert len(seen) >= 2


def test_epo_ops_first_fetch_looks_back_a_bounded_window():
    from keeptabs.scholarly import fetch_epo_ops

    web = _ops_web()
    fetch_epo_ops(_source("epo_ops", "ta=music"), state={}, http_get=web, env=OPS_ENV, today=lambda: TODAY)
    assert _query(web.calls[1]["url"])["q"] == "(ta=music) and pd>=20261106"  # 30 days before 2026-12-06


def test_epo_ops_no_hit_is_an_empty_result_and_the_cursor_moves_on():
    from keeptabs.scholarly import fetch_epo_ops

    web = _ops_web(search_status=404)
    items, state = fetch_epo_ops(
        _source("epo_ops", "ta=zzz"), state={"since": "2026-12-05"}, http_get=web, env=OPS_ENV, today=lambda: TODAY
    )
    assert items == [] and state == {"since": "2026-12-06"}


def test_epo_ops_never_asks_past_the_last_position_ops_serves(monkeypatch):
    from keeptabs import scholarly
    from keeptabs.scholarly import fetch_epo_ops

    full = json.loads((DATA / "epo_ops_search.json").read_text())
    full["ops:world-patent-data"]["ops:biblio-search"]["@total-result-count"] = "99999"
    web = _ops_web(lambda url: json.dumps(full).encode())
    monkeypatch.setattr(scholarly, "EPO_OPS_MAX_POSITION", 4)
    monkeypatch.setattr(scholarly, "EPO_OPS_MAX_RANGE", 2)
    fetch_epo_ops(
        {**_source("epo_ops", "ta=music"), "max_items": 50}, state={}, http_get=web, env=OPS_ENV, today=lambda: TODAY
    )
    assert [_query(c["url"])["Range"] for c in web.calls[1:]] == ["1-2", "3-4"]


def test_the_stock_http_get_turns_an_http_error_into_an_explained_refusal(monkeypatch):
    """A 403 raises in urllib; the scholarly fetchers read it as a reply, so the OPS reason survives."""
    import io
    import urllib.error

    from keeptabs import fetchers
    from keeptabs.scholarly import fetch_epo_ops

    def refuse(request, timeout=None):
        url = request.full_url
        if "accesstoken" in url:
            return _FakeReply(200, (DATA / "epo_ops_token.json").read_bytes())
        raise urllib.error.HTTPError(url, 403, "Forbidden", {"X-Rejection-Reason": "IndividualQuotaPerHour"}, io.BytesIO(b"quota"))

    monkeypatch.setattr(fetchers.urllib.request, "urlopen", refuse)
    with pytest.raises(RuntimeError, match=r"ops.epo.org answered HTTP 403 \(IndividualQuotaPerHour\)"):
        fetch_epo_ops(_source("epo_ops", "ta=music"), state={}, env=OPS_ENV, today=lambda: TODAY)


class _FakeReply:
    def __init__(self, status, body):
        self.status, self._body, self.headers = status, body, {}

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_http_get_adds_headers_and_posts_a_body_and_keeps_credentials_off_redirects(monkeypatch):
    from keeptabs import fetchers

    seen = {}

    def capture(request, timeout=None):
        seen["request"] = request
        return _FakeReply(200, b"{}")

    monkeypatch.setattr(fetchers.urllib.request, "urlopen", capture)
    fetchers.http_get("https://example.org/x", headers={"Authorization": "Bearer t", "Accept": "application/json"}, data=b"a=b")
    request = seen["request"]
    assert request.get_method() == "POST" and request.data == b"a=b"
    assert request.get_header("Accept") == "application/json"  # replaces the default
    assert request.get_header("User-agent") == fetchers.USER_AGENT
    assert "Authorization" not in request.headers  # unredirected: not copied to another host on a 3xx
    assert request.unredirected_hdrs["Authorization"] == "Bearer t"
    fetchers.http_get("https://example.org/x")
    assert seen["request"].get_method() == "GET"


def test_pubmed_pages_past_200_ids_and_summarises_in_batches():
    ids = [str(n) for n in range(1, 451)]

    def web(url, **kw):
        web.urls.append(url)
        q = _query(url)
        if "esearch.fcgi" in url:
            start, size = int(q["retstart"]), int(q["retmax"])
            page = {"esearchresult": {"count": "450", "idlist": ids[start : start + size]}}
            return Response(200, json.dumps(page).encode())
        result = {i: {"title": f"t{i}", "articleids": []} for i in q["id"].split(",")}
        return Response(200, json.dumps({"result": result}).encode())

    web.urls = []
    items, state = fetch_pubmed(_source("pubmed", "x"), state={"since": "2026-12-01"}, http_get=web, env={}, today=lambda: TODAY)
    assert len(items) == 450  # every new record, not the first 200
    summaries = [u for u in web.urls if "esummary" in u]
    assert len(summaries) == 3 and all(len(_query(u)["id"].split(",")) <= 200 for u in summaries)


def test_pubmed_says_when_it_cannot_parse_the_query():
    web = lambda url, **kw: Response(200, b'{"esearchresult": {"ERROR": "Invalid query"}}')  # noqa: E731
    with pytest.raises(RuntimeError, match="could not run the query"):
        fetch_pubmed(_source("pubmed", "x"), state={}, http_get=web, env={}, today=lambda: TODAY)


def test_pubmed_quiet_day_with_an_unknown_term_is_not_an_error():
    reply = {"count": "0", "idlist": [], "errorlist": {"phrasesnotfound": ["musictherapyy"], "fieldsnotfound": []}}
    web = lambda url, **kw: Response(200, json.dumps({"esearchresult": reply}).encode())  # noqa: E731
    items, _ = fetch_pubmed(_source("pubmed", "x"), state={"since": "2026-12-01"}, http_get=web, env={}, today=lambda: TODAY)
    assert items == []  # a partly matching query reports unknown terms too


def test_the_same_doi_from_openalex_and_crossref_has_one_url():
    doi = "10.1175/1520-0485(2003)033<0170:AMSOIT>2.0.CO;2"
    alex = {"results": [{"id": "https://openalex.org/W1", "doi": f"https://doi.org/{doi.lower()}", "display_name": "T"}], "meta": {"next_cursor": None}}
    cross = {"message": {"items": [{"DOI": doi, "URL": f"http://dx.doi.org/{doi}", "title": ["T"]}]}}
    a, _ = fetch_openalex(_source("openalex", "x"), state={}, http_get=lambda u, **k: Response(200, json.dumps(alex).encode()), env={}, today=lambda: TODAY)
    c, _ = fetch_crossref(_source("crossref", "x"), state={}, http_get=lambda u, **k: Response(200, json.dumps(cross).encode()), env={}, today=lambda: TODAY)
    assert a[0]["url"] == c[0]["url"]


def _openalex_window(*works):
    """An OpenAlex stub serving ``(number, publication_date)`` works, two a page."""
    results = [{"id": f"https://openalex.org/W{n}", "display_name": "t", "publication_date": d} for n, d in works]

    def web(url, **kw):
        start = 0 if _query(url)["cursor"] == "*" else int(_query(url)["cursor"])
        more = str(start + 2) if start + 2 < len(results) else None
        return Response(200, json.dumps({"results": results[start : start + 2], "meta": {"next_cursor": more}}).encode())

    return web


def _numbers(items):
    return [int(i["guid"].rsplit("W", 1)[1]) for i in items]


def test_openalex_works_already_delivered_do_not_use_up_the_cap(monkeypatch):
    monkeypatch.setattr("keeptabs.scholarly.SAFETY_MAX_ITEMS", 2)
    web = _openalex_window(*[(n, "2026-12-01") for n in range(1, 8)])

    def fetch(state):
        return fetch_openalex(_source("openalex", "x", max_items=2), state=state, http_get=web, env={}, today=lambda: TODAY)

    first, state = fetch({})
    assert _numbers(first) == [1, 2] and set(state["seen"]) == {f"https://openalex.org/W{n}" for n in (1, 2)}
    second, state = fetch(state)
    assert _numbers(second) == [3, 4]  # the two seen ones are passed over
    third, state = fetch(state)
    assert _numbers(third) == [5, 6]  # what the cap cut off is taken later


def test_openalex_forgets_delivered_works_that_left_the_window():
    web = _openalex_window((3, "2026-12-05"))
    state = {"since": "2026-12-05", "seen": {"old": "2026-11-01", "undated": None, "edge": "2026-11-22", "recent": "2026-12-01"}}
    _, after = fetch_openalex(_source("openalex", "x"), state=state, http_get=web, env={}, today=lambda: TODAY)
    assert set(after["seen"]) == {"edge", "recent", "https://openalex.org/W3"}
