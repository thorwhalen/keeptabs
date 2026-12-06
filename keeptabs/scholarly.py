"""Scholarly sources: OpenAlex, Crossref, PubMed and Europe PMC.

Each fetcher follows the fetcher contract of :mod:`keeptabs.fetchers`
(``fetch(source, *, state, http_get) -> (items, state)``) and keeps one date in its
cursor, ``since``: the day of the last fetch. The next fetch asks for what is dated
on or after the day *before* it (:data:`OVERLAP_DAYS`), so an item that arrives late
is still seen; the engine stores each item once, so the overlap costs nothing. The
first fetch has no date filter and takes the newest ``max_items``.

Targets, by kind:

- ``openalex``: an OpenAlex ``filter`` string, e.g. ``primary_topic.id:T11309``;
- ``crossref``: a Crossref ``filter`` string, e.g. ``container-title:Computer Music Journal``;
- ``pubmed``: a PubMed query, e.g. ``"music therapy"[Title/Abstract]``;
- ``europepmc``: a Europe PMC query, e.g. ``"music therapy" AND OPEN_ACCESS:y``.

Keys and contact addresses come from the environment (``env=``), never from a spec,
and every one is optional: ``OPENALEX_API_KEY`` and ``OPENALEX_MAILTO`` (a larger
daily budget), ``CROSSREF_MAILTO`` (Crossref's polite pool), ``NCBI_API_KEY``
(10 requests per second instead of 3). The services' replies are other people's
text: it is stripped of markup here and escaped again where it is rendered.
"""

import json
import os
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote, urlencode

from keeptabs.fetchers import http_get as _http_get
from keeptabs.fetchers import strip_html

OPENALEX_API = "https://api.openalex.org/works"
CROSSREF_API = "https://api.crossref.org/works"
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
EUROPEPMC_API = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
PUBMED_URL = "https://pubmed.ncbi.nlm.nih.gov"
DOI_URL = "https://doi.org"
OVERLAP_DAYS = 1
SUMMARY_CHARS = 2000
OPENALEX_MAX_PER_PAGE = 200
CROSSREF_MAX_ROWS = 1000
EUROPEPMC_MAX_PAGE = 1000
PUBMED_MAX_RETMAX = 200


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _since(state, today) -> str | None:
    """The day to ask from: the day before the last fetch, or ``None`` on the first."""
    last = (state or {}).get("since")
    if not last:
        return None
    return (date.fromisoformat(last) - timedelta(days=OVERLAP_DAYS)).isoformat()


def _next_state(state, today) -> dict:
    return {**state, "since": today.isoformat()}


def _json(url, http_get):
    return json.loads(http_get(url).body)


def _doi_url(doi) -> str | None:
    return f"{DOI_URL}/{quote(doi, safe='/()')}" if doi else None


def _join_filters(*parts) -> str:
    return ",".join(p for p in parts if p)


def _abstract_from_inverted_index(index) -> str:
    """OpenAlex stores an abstract as ``{word: [positions]}``; put the words back in order.

    >>> _abstract_from_inverted_index({"world": [1], "Hello": [0]})
    'Hello world'
    """
    positions = {}
    for word, spots in (index or {}).items():
        for spot in spots:
            positions[spot] = word
    return " ".join(positions[i] for i in sorted(positions))


def fetch_openalex(
    source, *, state, http_get=_http_get, env=os.environ, today=_today
):
    """The newest OpenAlex works matching the filter ``source['target']``."""
    today = today()
    since = _since(state, today)
    limit = source["max_items"]
    params = {
        "filter": _join_filters(
            source["target"], f"from_publication_date:{since}" if since else None
        ),
        "sort": "publication_date:desc",
        "per-page": min(limit, OPENALEX_MAX_PER_PAGE),
        "select": "id,doi,display_name,publication_date,authorships,"
        "abstract_inverted_index,primary_location,cited_by_count",
        "cursor": "*",
    }
    for param, name in (("api_key", "OPENALEX_API_KEY"), ("mailto", "OPENALEX_MAILTO")):
        if env.get(name):
            params[param] = env[name]
    items = []
    while len(items) < limit:
        reply = _json(f"{OPENALEX_API}?{urlencode(params, safe=':,*')}", http_get)
        for work in reply.get("results", []):
            authors = [
                (a.get("author") or {}).get("display_name")
                for a in work.get("authorships") or []
            ]
            venue = ((work.get("primary_location") or {}).get("source") or {}).get(
                "display_name"
            )
            items.append(
                {
                    "url": work.get("doi") or work["id"],
                    "title": strip_html(work.get("display_name") or ""),
                    "summary": strip_html(
                        _abstract_from_inverted_index(work.get("abstract_inverted_index"))
                    )[:SUMMARY_CHARS],
                    "published": work.get("publication_date"),
                    "author": ", ".join(a for a in authors if a) or None,
                    "guid": work["id"],
                    "extra": {
                        "venue": venue,
                        "cited_by_count": work.get("cited_by_count"),
                    },
                }
            )
        next_cursor = (reply.get("meta") or {}).get("next_cursor")
        if not next_cursor or not reply.get("results"):
            break
        params["cursor"] = next_cursor
    return items[:limit], _next_state(state, today)


def _crossref_date(parts) -> str | None:
    """An ISO date (or year, or year-month) from Crossref's ``date-parts``."""
    try:
        numbers = (parts or {}).get("date-parts", [[]])[0]
    except (AttributeError, IndexError, TypeError):
        return None
    if not numbers or numbers[0] is None:
        return None
    return "-".join([f"{numbers[0]:04d}"] + [f"{n:02d}" for n in numbers[1:3]])


def fetch_crossref(source, *, state, http_get=_http_get, env=os.environ, today=_today):
    """The newest Crossref works (by index date) matching the filter ``source['target']``."""
    today = today()
    since = _since(state, today)
    limit = min(source["max_items"], CROSSREF_MAX_ROWS)
    params = {
        "filter": _join_filters(
            source["target"], f"from-index-date:{since}" if since else None
        ),
        "rows": limit,
        "sort": "indexed",
        "order": "desc",
        "select": "DOI,title,URL,abstract,author,container-title,indexed,issued,published",
    }
    if env.get("CROSSREF_MAILTO"):
        params["mailto"] = env["CROSSREF_MAILTO"]
    reply = _json(f"{CROSSREF_API}?{urlencode(params, safe=':,*')}", http_get)
    items = []
    for work in (reply.get("message") or {}).get("items", []):
        authors = [
            " ".join(filter(None, [a.get("given"), a.get("family")])) or a.get("name")
            for a in work.get("author") or []
        ]
        titles = work.get("title") or []
        containers = work.get("container-title") or []
        items.append(
            {
                "url": work.get("URL") or _doi_url(work.get("DOI")),
                "title": strip_html(titles[0]) if titles else work.get("DOI", ""),
                "summary": strip_html(work.get("abstract") or "")[:SUMMARY_CHARS],
                "published": _crossref_date(work.get("issued"))
                or _crossref_date(work.get("published")),
                "author": ", ".join(a for a in authors if a) or None,
                "guid": work.get("DOI"),
                "extra": {"venue": containers[0] if containers else None},
            }
        )
    return [i for i in items if i["url"]], _next_state(state, today)


def fetch_pubmed(source, *, state, http_get=_http_get, env=os.environ, today=_today):
    """Records newly entered into PubMed that match the query ``source['target']``.

    Two E-utilities calls: ``esearch`` for the PMIDs (by entry date), then
    ``esummary`` for their records. The summary carries no abstract. Combine MeSH
    terms with free text in the query: newly added records often lack their MeSH terms.
    """
    today = today()
    since = _since(state, today)
    term = source["target"]
    if since:
        term = f'({term}) AND ("{since.replace("-", "/")}"[edat] : "3000"[edat])'
    key = {"api_key": env["NCBI_API_KEY"]} if env.get("NCBI_API_KEY") else {}
    search = _json(
        f"{EUTILS}/esearch.fcgi?"
        + urlencode(
            {
                "db": "pubmed",
                "term": term,
                "retmax": min(source["max_items"], PUBMED_MAX_RETMAX),
                "retmode": "json",
                "sort": "pub_date",
                **key,
            }
        ),
        http_get,
    )
    ids = (search.get("esearchresult") or {}).get("idlist") or []
    if not ids:
        return [], _next_state(state, today)
    summary = _json(
        f"{EUTILS}/esummary.fcgi?"
        + urlencode({"db": "pubmed", "id": ",".join(ids), "retmode": "json", **key}),
        http_get,
    ).get("result", {})
    items = []
    for pmid in ids:
        record = summary.get(pmid)
        if not record:
            continue
        doi = next(
            (
                a.get("value")
                for a in record.get("articleids") or []
                if a.get("idtype") == "doi"
            ),
            None,
        )
        authors = [a.get("name") for a in record.get("authors") or []]
        items.append(
            {
                "url": f"{PUBMED_URL}/{pmid}/",
                "title": strip_html(record.get("title") or ""),
                "summary": "",
                "published": record.get("sortpubdate") or record.get("pubdate"),
                "author": ", ".join(a for a in authors if a) or None,
                "guid": f"pmid:{pmid}",
                "extra": {
                    "venue": record.get("fulljournalname") or record.get("source"),
                    "doi": doi,
                },
            }
        )
    return items, _next_state(state, today)


def fetch_europepmc(source, *, state, http_get=_http_get, env=os.environ, today=_today):
    """The newest Europe PMC records (by first index date) matching ``source['target']``."""
    today = today()
    since = _since(state, today)
    query = source["target"]
    if since:
        query = f"({query}) AND FIRST_IDATE:[{since} TO *]"
    limit = source["max_items"]
    params = {
        "query": query,
        "format": "json",
        "resultType": "core",
        "sort": "FIRST_IDATE_D desc",
        "pageSize": min(limit, EUROPEPMC_MAX_PAGE),
        "cursorMark": "*",
    }
    items = []
    while len(items) < limit:
        reply = _json(f"{EUROPEPMC_API}?{urlencode(params)}", http_get)
        results = (reply.get("resultList") or {}).get("result", [])
        for record in results:
            doi = record.get("doi")
            items.append(
                {
                    "url": _doi_url(doi)
                    or f"https://europepmc.org/article/{record['source']}/{record['id']}",
                    "title": strip_html(record.get("title") or ""),
                    "summary": strip_html(record.get("abstractText") or "")[
                        :SUMMARY_CHARS
                    ],
                    "published": record.get("firstPublicationDate"),
                    "author": strip_html(record.get("authorString") or "") or None,
                    "guid": f"{record['source']}:{record['id']}",
                    "extra": {
                        "venue": ((record.get("journalInfo") or {}).get("journal") or {}).get(
                            "title"
                        ),
                        "open_access": record.get("isOpenAccess") == "Y",
                    },
                }
            )
        cursor = reply.get("nextCursorMark")
        if not results or not cursor or cursor == params["cursorMark"]:
            break
        params["cursorMark"] = cursor
    return items[:limit], _next_state(state, today)


SCHOLARLY_FETCHERS = {
    "openalex": fetch_openalex,
    "crossref": fetch_crossref,
    "pubmed": fetch_pubmed,
    "europepmc": fetch_europepmc,
}
