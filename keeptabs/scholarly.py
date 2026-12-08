"""Scholarly and patent sources: OpenAlex, Crossref, PubMed, Europe PMC and EPO OPS.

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
- ``europepmc``: a Europe PMC query, e.g. ``"music therapy" AND OPEN_ACCESS:y``;
- ``epo_ops``: an EPO Open Patent Services CQL query, e.g. ``ta=(music and synthesis)``.

Keys and contact addresses come from the environment (``env=``), never from a spec,
and every one is optional: ``OPENALEX_API_KEY`` and ``OPENALEX_MAILTO`` (a larger
daily budget), ``CROSSREF_MAILTO`` (Crossref's polite pool), ``NCBI_API_KEY``
(10 requests per second instead of 3). ``epo_ops`` is the exception: it needs
``EPO_OPS_KEY`` and ``EPO_OPS_SECRET`` (registration at developers.epo.org), sent
only to the token endpoint, and a fetch without them says so. The services' replies are other people's
text: it is stripped of markup here and escaped again where it is rendered.
"""

import base64
import json
import os
import urllib.error
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote, unquote, urlencode, urlparse

from keeptabs.fetchers import Response
from keeptabs.fetchers import http_get as _http_get
from keeptabs.fetchers import strip_html
from keeptabs.spec import target_field

OPENALEX_API = "https://api.openalex.org/works"
CROSSREF_API = "https://api.crossref.org/works"
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
EUROPEPMC_API = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
EPO_OPS_TOKEN_API = "https://ops.epo.org/3.2/auth/accesstoken"
EPO_OPS_SEARCH_API = (
    "https://ops.epo.org/3.2/rest-services/published-data/search/biblio"
)
ESPACENET_URL = "https://worldwide.espacenet.com/patent/search"
PUBMED_URL = "https://pubmed.ncbi.nlm.nih.gov"
DOI_URL = "https://doi.org"
OVERLAP_DAYS = 1
OPENALEX_OVERLAP_DAYS = (
    14  # OpenAlex often indexes a work weeks after its publication date
)
SAFETY_MAX_ITEMS = 1000  # what one fetch may take once a date cursor bounds it
SUMMARY_CHARS = 2000
OPENALEX_MAX_PER_PAGE = 200
CROSSREF_MAX_ROWS = 1000
EUROPEPMC_MAX_PAGE = 1000
PUBMED_MAX_RETMAX = 200
EPO_OPS_MAX_RANGE = 100  # documents one biblio search request may return
EPO_OPS_MAX_POSITION = 2000  # OPS returns nothing past this result position
EPO_OPS_FIRST_LOOKBACK_DAYS = (
    30  # OPS cannot sort: the first fetch asks for this window
)


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _target(source) -> str:
    """What to fetch: the source's kind-specific field (``filter`` or ``query``), else ``target``."""
    return source.get(target_field(source["kind"])) or source["target"]


def _since(state, today, *, overlap=OVERLAP_DAYS) -> str | None:
    """The day to ask from: ``overlap`` days before the last fetch, or ``None`` on the
    first fetch (and when the stored day is unreadable)."""
    last = (state or {}).get("since")
    try:
        return (date.fromisoformat(last) - timedelta(days=overlap)).isoformat()
    except (TypeError, ValueError):
        return None


def _limit(source, since) -> int:
    """Once a date bounds the fetch, take everything new (up to a safety cap) rather
    than only ``max_items``: the cursor moves on, so what is cut off would be lost."""
    return max(source["max_items"], SAFETY_MAX_ITEMS) if since else source["max_items"]


def _next_state(state, today) -> dict:
    return {**state, "since": today.isoformat()}


def _get(url, http_get, **request):
    """``http_get(url, **request)`` (``request``: extra arguments, passed only when
    given), with an HTTP error status returned as a reply instead of raised: the stock
    ``http_get`` raises on every status but 304, which would hide the headers a service
    explains itself with (``Retry-After``, a rejection reason)."""
    try:
        return http_get(url, **request)
    except urllib.error.HTTPError as error:
        try:
            body = error.read()
        except Exception:  # noqa: BLE001 - the status is what matters
            body = b""
        return Response(
            error.code, body, {k.lower(): v for k, v in (error.headers or {}).items()}
        )


def _check(reply, url, *, hint=""):
    """Raise for a status other than 200: the error names the host, never the URL (it
    can carry a key); ``Retry-After`` and a service's rejection reason are passed on."""
    if reply.status == 200:
        return
    headers = reply.headers or {}
    retry, reason = headers.get("retry-after"), headers.get("x-rejection-reason")
    raise RuntimeError(
        f"{urlparse(url).netloc} answered HTTP {reply.status}"
        + (f" ({reason})" if reason else "")
        + (f" (retry after {retry}s)" if retry else "")
        + hint
    )


def _json(url, http_get, **request):
    """The JSON reply to a GET; a non-200 status is an error (:func:`_check`)."""
    reply = _get(url, http_get, **request)
    _check(reply, url)
    return json.loads(reply.body)


_DOI_PREFIXES = (
    "https://doi.org/",
    "http://doi.org/",
    "https://dx.doi.org/",
    "http://dx.doi.org/",
    "doi:",
)


def _doi_url(doi) -> str | None:
    """One URL per DOI, however a service spells it (bare, ``doi:``, a doi.org URL,
    percent-encoded or not), so the same work from two sources has one key.

    >>> _doi_url("https://doi.org/10.1175/1520-0485(2003)033%3C0170:AMSOIT%3E2.0.CO;2") == _doi_url(
    ...     "10.1175/1520-0485(2003)033<0170:amsoit>2.0.co;2")
    True
    >>> _doi_url("10.1234/50%25off")  # a literal % stays one
    'https://doi.org/10.1234/50%2525off'
    """
    if not doi:
        return None
    bare = doi.strip()
    for prefix in _DOI_PREFIXES:
        if bare.lower().startswith(prefix):
            bare = bare[len(prefix) :]
            if prefix.startswith(
                "http"
            ):  # a URL may be percent-encoded; a bare DOI is literal
                bare = unquote(bare)
            break
    return f"{DOI_URL}/{quote(bare.lower(), safe='/()')}"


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


def fetch_openalex(source, *, state, http_get=_http_get, env=os.environ, today=_today):
    """The newest OpenAlex works matching the filter ``source['target']``."""
    today = today()
    since = _since(state, today, overlap=OPENALEX_OVERLAP_DAYS)
    limit = _limit(source, since)
    params = {
        "filter": _join_filters(
            _target(source),
            f"from_publication_date:{since}" if since else None,
            f"to_publication_date:{today.isoformat()}",  # future-dated works would crowd out the rest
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
                    "url": _doi_url(work.get("doi")) or work.get("id"),
                    "title": strip_html(work.get("display_name") or ""),
                    "summary": strip_html(
                        _abstract_from_inverted_index(
                            work.get("abstract_inverted_index")
                        )
                    )[:SUMMARY_CHARS],
                    "published": work.get("publication_date"),
                    "author": ", ".join(a for a in authors if a) or None,
                    "guid": work.get("id"),
                    "extra": {
                        "venue": venue,
                        "cited_by_count": work.get("cited_by_count"),
                    },
                }
            )
        next_cursor = (reply.get("meta") or {}).get("next_cursor")
        if (
            not next_cursor
            or next_cursor == params["cursor"]
            or not reply.get("results")
        ):
            break
        params["cursor"] = next_cursor
    return [i for i in items if i["url"]][:limit], _next_state(state, today)


def _crossref_date(parts) -> str | None:
    """An ISO date (or year, or year-month) from Crossref's ``date-parts``."""
    try:
        numbers = (parts or {}).get("date-parts", [[]])[0]
    except (AttributeError, IndexError, TypeError):
        return None
    known = []
    for number in numbers[:3]:
        if number is None:
            break
        known.append(number)
    if not known:
        return None
    return "-".join([f"{known[0]:04d}"] + [f"{n:02d}" for n in known[1:]])


def fetch_crossref(source, *, state, http_get=_http_get, env=os.environ, today=_today):
    """The newest Crossref works (by creation date) matching the filter ``source['target']``."""
    today = today()
    since = _since(state, today)
    limit = min(_limit(source, since), CROSSREF_MAX_ROWS)
    params = {
        "filter": _join_filters(
            _target(source), f"from-created-date:{since}" if since else None
        ),
        "rows": limit,
        "sort": "created",
        "order": "desc",
        "select": "DOI,title,URL,abstract,author,container-title,created,issued,published",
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
                "url": _doi_url(work.get("DOI")) or work.get("URL"),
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


def _pubmed_date(value) -> str | None:
    """``'2026/12/02 00:00'`` (PubMed's sort date) as ``'2026-12-02'``."""
    day = (value or "").split(" ")[0].replace("/", "-")
    try:
        return date.fromisoformat(day).isoformat()
    except ValueError:
        return None


def _raise_for_pubmed_errors(found) -> None:
    """esearch answers 200 even when it cannot parse the query: its ``ERROR`` is raised.
    An unknown term (``errorlist``/``warninglist``) is not: a valid query reports one
    too, and a watched term may simply have no record yet."""
    if found.get("ERROR"):
        raise RuntimeError(f"PubMed could not run the query: {found['ERROR']}")


def fetch_pubmed(source, *, state, http_get=_http_get, env=os.environ, today=_today):
    """Records newly entered into PubMed that match the query ``source['target']``.

    Two E-utilities calls: ``esearch`` for the PMIDs (by entry date), then
    ``esummary`` for their records. The summary carries no abstract. Combine MeSH
    terms with free text in the query: newly added records often lack their MeSH terms.
    """
    today = today()
    since = _since(state, today)
    term = _target(source)
    if since:
        term = f'({term}) AND ("{since.replace("-", "/")}"[edat] : "3000"[edat])'
    key = {"api_key": env["NCBI_API_KEY"]} if env.get("NCBI_API_KEY") else {}
    limit = _limit(source, since)
    ids = []
    while len(ids) < limit:  # esearch returns at most PUBMED_MAX_RETMAX ids a page
        asked = min(limit - len(ids), PUBMED_MAX_RETMAX)
        found = (
            _json(
                f"{EUTILS}/esearch.fcgi?"
                + urlencode(
                    {
                        "db": "pubmed",
                        "term": term,
                        "retstart": len(ids),
                        "retmax": asked,
                        "retmode": "json",
                        "sort": "pub_date",
                        **key,
                    }
                ),
                http_get,
            ).get("esearchresult")
            or {}
        )
        _raise_for_pubmed_errors(found)
        page = found.get("idlist") or []
        ids += page
        count = found.get("count")
        if len(page) < asked or (count is not None and len(ids) >= int(count)):
            break  # the last page
    if not ids:
        return [], _next_state(state, today)
    summary = {}
    for start in range(
        0, len(ids), PUBMED_MAX_RETMAX
    ):  # a long id list would overflow the URL
        batch = ids[start : start + PUBMED_MAX_RETMAX]
        summary.update(
            _json(
                f"{EUTILS}/esummary.fcgi?"
                + urlencode(
                    {"db": "pubmed", "id": ",".join(batch), "retmode": "json", **key}
                ),
                http_get,
            ).get("result", {})
        )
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
                "url": _doi_url(doi) or f"{PUBMED_URL}/{pmid}/",
                "title": strip_html(record.get("title") or ""),
                "summary": "",
                "published": _pubmed_date(record.get("sortpubdate"))
                or record.get("pubdate"),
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
    query = _target(source)
    if since:
        query = f"({query}) AND FIRST_IDATE:[{since} TO *]"
    limit = _limit(source, since)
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
            if not record.get("id") or not record.get("source"):
                continue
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
                        "venue": (
                            (record.get("journalInfo") or {}).get("journal") or {}
                        ).get("title"),
                        "open_access": record.get("isOpenAccess") == "Y",
                    },
                }
            )
        cursor = reply.get("nextCursorMark")
        if not results or not cursor or cursor == params["cursorMark"]:
            break
        params["cursorMark"] = cursor
    return items[:limit], _next_state(state, today)


def _aslist(value):
    """OPS's JSON turns a one-element collection into the element itself."""
    return value if isinstance(value, list) else [] if value is None else [value]


def _ops_token(http_get, env) -> str:
    """An OPS access token (OAuth client credentials), from ``EPO_OPS_KEY`` and
    ``EPO_OPS_SECRET``. Neither appears in an error message."""
    key, secret = env.get("EPO_OPS_KEY"), env.get("EPO_OPS_SECRET")
    if not (key and secret):
        raise RuntimeError(
            "epo_ops needs EPO_OPS_KEY and EPO_OPS_SECRET in the environment "
            "(register an application at developers.epo.org)"
        )
    basic = base64.b64encode(f"{key}:{secret}".encode()).decode()
    reply = _get(
        EPO_OPS_TOKEN_API,
        http_get,
        headers={
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data=b"grant_type=client_credentials",
    )
    _check(reply, EPO_OPS_TOKEN_API, hint=": check EPO_OPS_KEY and EPO_OPS_SECRET")
    token = json.loads(reply.body).get("access_token")
    if not token:
        raise RuntimeError("the EPO OPS token reply holds no access_token")
    return token


def _ops_text(node) -> str:
    """The ``$`` text of an OPS JSON node (or the first of several)."""
    node = _aslist(node)[0] if node else None
    return (node or {}).get("$", "") if isinstance(node, dict) else ""


def _ops_date(compact) -> str | None:
    """``20261203`` as ``2026-12-03``."""
    if compact and len(compact) == 8 and compact.isdigit():
        return f"{compact[:4]}-{compact[4:6]}-{compact[6:]}"
    return None


def _ops_pick(nodes, lang="en") -> dict:
    """The ``lang`` node of an OPS JSON collection, else its first, else ``{}``."""
    nodes = _aslist(nodes)
    return next((n for n in nodes if n.get("@lang") == lang), nodes[0] if nodes else {})


def _ops_applicants(biblio) -> list:
    """Applicant names, in the ``epodoc`` form (``original`` repeats them)."""
    applicants = ((biblio.get("parties") or {}).get("applicants") or {}).get(
        "applicant"
    )
    return [
        _ops_text((a.get("applicant-name") or {}).get("name"))
        for a in _aslist(applicants)
        if a.get("@data-format", "epodoc") == "epodoc"
    ]


def _ops_item(doc) -> dict | None:
    if not doc.get("@doc-number"):
        return None
    biblio = doc.get("bibliographic-data") or {}
    country, kind = doc.get("@country", ""), doc.get("@kind", "")
    number = f"{country}{doc['@doc-number']}{kind}"
    ids = _aslist((biblio.get("publication-reference") or {}).get("document-id"))
    docdb = next((i for i in ids if i.get("@document-id-type") == "docdb"), {})
    abstract = _ops_pick(doc.get("abstract"))
    return {
        "url": f"{ESPACENET_URL}?{urlencode({'q': f'pn={number}'})}",
        "title": strip_html(_ops_pick(biblio.get("invention-title")).get("$", ""))
        or number,
        "summary": strip_html(
            " ".join(_ops_text(p) for p in _aslist(abstract.get("p")))
        )[:SUMMARY_CHARS],
        "published": _ops_date(_ops_text(docdb.get("date"))),
        "author": ", ".join(a for a in _ops_applicants(biblio) if a) or None,
        "guid": f"ops:{number}",
        "extra": {"family_id": doc.get("@family-id")},
    }


def fetch_epo_ops(source, *, state, http_get=_http_get, env=os.environ, today=_today):
    """Patent documents published since the last fetch that match the CQL query
    ``source['target']`` (EPO Open Patent Services).

    One token call (OAuth client credentials), then ``published-data/search/biblio``
    pages of up to :data:`EPO_OPS_MAX_RANGE` documents. OPS cannot sort, so the query
    is always bounded by ``pd>=`` a day before the last fetch (the first fetch looks
    back :data:`EPO_OPS_FIRST_LOOKBACK_DAYS` days). No hit is an HTTP 404 from OPS,
    taken as an empty result; any other refusal (quota, credentials) is an error that
    names the host and OPS's reason.
    """
    today = today()
    since = (
        _since(state, today)
        or (today - timedelta(days=EPO_OPS_FIRST_LOOKBACK_DAYS)).isoformat()
    )
    query = f"({_target(source)}) and pd>={since.replace('-', '')}"
    limit = _limit(source, since)
    auth = {
        "Authorization": f"Bearer {_ops_token(http_get, env)}",
        "Accept": "application/json",
    }
    items, start = [], 1
    while len(items) < limit and start <= EPO_OPS_MAX_POSITION:
        end = min(
            start + min(limit - len(items), EPO_OPS_MAX_RANGE) - 1, EPO_OPS_MAX_POSITION
        )
        url = (
            f"{EPO_OPS_SEARCH_API}?{urlencode({'q': query, 'Range': f'{start}-{end}'})}"
        )
        reply = _get(url, http_get, headers=auth)
        if reply.status == 404:  # OPS answers "no hit" as not found
            break
        _check(reply, url)
        search = (json.loads(reply.body).get("ops:world-patent-data") or {}).get(
            "ops:biblio-search"
        ) or {}
        total = int(search.get("@total-result-count") or 0)
        docs = _aslist(
            (search.get("ops:search-result") or {}).get("exchange-documents")
        )
        items.extend(
            item for d in docs if (item := _ops_item(d.get("exchange-document") or {}))
        )
        start = end + 1
        if not docs or start > total:
            break
    return items[:limit], _next_state(state, today)


SCHOLARLY_FETCHERS = {
    "openalex": fetch_openalex,
    "crossref": fetch_crossref,
    "pubmed": fetch_pubmed,
    "europepmc": fetch_europepmc,
    "epo_ops": fetch_epo_ops,
}
