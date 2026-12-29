"""Acquiring raw items from each kind of source.

A fetcher is a function ``fetch(source, *, state, http_get) -> (items, state)``:

- ``source`` is one normalized source record of a spec,
- ``state`` is what the fetcher stored last time (validators, cursors),
- ``http_get`` is the one door to the network, so tests and other HTTP clients
  replace it with a single argument. Its contract: ``http_get(url, *, etag=None,
  last_modified=None, timeout=..., headers=None, data=None) -> Response``; a fetcher
  passes ``headers`` (credentials) or ``data`` (a POST body) only when it needs them,
  so a replacement that predates them still serves every other kind. A replacement
  must not log those arguments: they can hold a credential,
- ``items`` are raw item dicts with at least ``url`` and ``title``; an item may
  also carry a ``key``, which then identifies it instead of its URL (a watched page
  keeps one item per version of the same URL), or an ``entry_url``, its URL with the
  fragment kept, which tells apart the entries of one feed that link to one page.

:data:`DEFAULT_FETCHERS` maps a source kind to its fetcher. Pass your own mapping
to :func:`keeptabs.engine.tick` to add a kind or replace one. A spec may use any
kind that has a fetcher at run time.

Everything a fetcher returns was written by other people: it is data, and it is
escaped again where it is rendered (:mod:`keeptabs.digest`).
"""

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import timedelta
from html import unescape
from urllib.parse import quote_plus, urldefrag, urlparse

from keeptabs.util import canonical_url, isoformat, item_id, to_datetime, utcnow

USER_AGENT = "keeptabs (+https://github.com/thorwhalen/keeptabs)"
HTTP_TIMEOUT_SECONDS = 30
ARXIV_API = "https://export.arxiv.org/api/query"
HACKERNEWS_API = "https://hn.algolia.com/api/v1/search_by_date"
GOOGLE_NEWS_RSS = "https://news.google.com/rss/search"
GITHUB = "https://github.com"
# a message can arrive days after the date its sender wrote on it
EMAIL_OVERLAP_DAYS = 3

_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")
_LINK_RE = re.compile(r"https?://[^\s\"'<>)\]]+")


@dataclass
class Response:
    """What a fetcher needs from an HTTP exchange."""

    status: int
    body: bytes = b""
    headers: dict = field(default_factory=dict)


def http_get(
    url: str,
    *,
    etag=None,
    last_modified=None,
    timeout=HTTP_TIMEOUT_SECONDS,
    headers=None,
    data=None,
) -> Response:
    """GET a URL politely: identified, and conditional when validators are known.

    ``headers`` adds or replaces request headers (an ``Authorization`` for a service
    that needs credentials); ``data`` (bytes) makes the request a POST with that body,
    for the token call of an OAuth service. A fetcher passes either one **only when it
    needs it**, so an ``http_get`` that predates them keeps working for every other kind.
    """
    sent = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if etag:
        sent["If-None-Match"] = etag
    if last_modified:
        sent["If-Modified-Since"] = last_modified
    secret = {k: v for k, v in (headers or {}).items() if k.lower() == "authorization"}
    sent.update({k: v for k, v in (headers or {}).items() if k not in secret})
    request = urllib.request.Request(url, data=data, headers=sent)
    for (
        name,
        value,
    ) in secret.items():  # never forwarded along a redirect, to another host
        request.add_unredirected_header(name, value)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            return Response(
                reply.status,
                reply.read(),
                {k.lower(): v for k, v in reply.headers.items()},
            )
    except urllib.error.HTTPError as error:
        if error.code == 304:
            return Response(304)
        raise


def http_reply(url, http_get, **request):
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


def check_reply(reply, url, *, hint=""):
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


def strip_html(text: str) -> str:
    """Readable text from an HTML fragment, with no tag left in it.

    Entities are decoded before tags are removed, so an escaped tag does not
    come back to life.

    >>> strip_html('<p>Hello&nbsp;<b>world</b></p>')
    'Hello world'
    >>> strip_html('safe &lt;script&gt;alert(1)&lt;/script&gt; text')
    'safe alert(1) text'
    """
    text = _TAG_RE.sub(" ", unescape(_TAG_RE.sub(" ", text or "")))
    return _SPACE_RE.sub(" ", text.replace("\xa0", " ")).strip()


def extract_links(text: str) -> list:
    """The distinct http(s) links in a text, in order of appearance.

    >>> extract_links('see https://a.example/x, and <a href="https://b.example">b</a>')
    ['https://a.example/x', 'https://b.example']
    """
    links = (link.rstrip(".,;") for link in _LINK_RE.findall(text or ""))
    return list(dict.fromkeys(links))


def _conditional_get(url, *, state, http_get):
    response = http_get(
        url, etag=state.get("etag"), last_modified=state.get("last_modified")
    )
    new_state = dict(state)
    if response.status != 304:
        new_state["etag"] = response.headers.get("etag")
        new_state["last_modified"] = response.headers.get("last-modified")
    return response, new_state


def _entry_url(link: str) -> dict:
    """The ``entry_url`` of a feed entry whose link has a fragment, else nothing.

    >>> _entry_url('https://example.com/changelog/#v2')
    {'entry_url': 'https://example.com/changelog#v2'}
    >>> _entry_url('https://example.com/changelog')
    {}
    """
    try:
        fragment = urldefrag(link).fragment
        if fragment and link.startswith("http"):
            return {"entry_url": f"{canonical_url(link)}#{fragment}"}
    except ValueError:  # a malformed link must not cost the entries around it
        pass
    return {}


def _parse_feed(body: bytes) -> tuple:
    """``(items, format)`` of a reply; the format is empty when it is not a feed."""
    import feedparser  # imported here so that importing keeptabs stays cheap

    def published(entry):
        parsed = entry.get("published_parsed") or entry.get("updated_parsed")
        if not parsed:
            return None
        return "%04d-%02d-%02dT%02d:%02d:%02d+00:00" % tuple(parsed[:6])

    parsed = feedparser.parse(body)
    items = [
        {
            "url": entry.get("link", ""),
            "title": strip_html(entry.get("title", "")),
            "summary": strip_html(entry.get("summary", ""))[:2000],
            "published": published(entry),
            "author": entry.get("author"),
            "guid": entry.get("id"),
            **_entry_url(entry["link"]),
        }
        for entry in parsed.entries
        if entry.get("link")
    ]
    return items, parsed.get("version") or ("unknown" if parsed.entries else "")


def _fetch_feed_url(url, source, *, state, http_get):
    # validators are sent only for a reply that was read as a feed: "not modified" would
    # otherwise vouch for a page that is not one
    known = state if state.get("format") else {}
    response, new_state = _conditional_get(url, state=known, http_get=http_get)
    if response.status == 304:
        return [], new_state
    items, new_state["format"] = _parse_feed(response.body)
    if not new_state["format"]:
        kind = response.headers.get("content-type") or "no content type"
        raise RuntimeError(
            f"{urlparse(url).netloc} answered with something that is not a feed ({kind}). "
            "The feed may have moved: look for its new address on the site."
        )
    return items[: source["max_items"]], new_state


def fetch_feed(source, *, state, http_get=http_get):
    """An RSS or Atom feed at ``source['url']``."""
    return _fetch_feed_url(source["url"], source, state=state, http_get=http_get)


def fetch_arxiv(source, *, state, http_get=http_get):
    """The newest arXiv papers matching ``source['query']`` (arXiv query syntax)."""
    url = (
        f"{ARXIV_API}?search_query={quote_plus(source['query'])}"
        f"&sortBy=submittedDate&sortOrder=descending&max_results={source['max_items']}"
    )
    return _fetch_feed_url(url, source, state=state, http_get=http_get)


def fetch_github_releases(source, *, state, http_get=http_get):
    """The releases of the repository ``source['repo']`` (``owner/name``)."""
    url = f"{GITHUB}/{source['repo']}/releases.atom"
    items, new_state = _fetch_feed_url(url, source, state=state, http_get=http_get)
    for item in items:
        item["title"] = f"{source['repo']} {item['title']}"
    return items, new_state


def fetch_news_search(source, *, state, http_get=http_get):
    """News articles matching ``source['query']``, through Google News RSS."""
    url = f"{GOOGLE_NEWS_RSS}?q={quote_plus(source['query'])}"
    return _fetch_feed_url(url, source, state=state, http_get=http_get)


def fetch_hackernews(source, *, state, http_get=http_get):
    """The newest Hacker News stories matching ``source['query']``."""
    url = f"{HACKERNEWS_API}?query={quote_plus(source['query'])}&tags=story&hitsPerPage={source['max_items']}"
    response = http_get(url)
    hits = json.loads(response.body).get("hits", [])
    return [
        {
            "url": hit.get("url")
            or f"https://news.ycombinator.com/item?id={hit['objectID']}",
            "title": strip_html(hit.get("title") or ""),
            "summary": strip_html(hit.get("story_text") or "")[:2000],
            "published": hit.get("created_at"),
            "author": hit.get("author"),
            "guid": f"hn:{hit['objectID']}",
            "extra": {"points": hit.get("points"), "comments": hit.get("num_comments")},
        }
        for hit in hits
    ], dict(state)


def _author_name(author):
    if not isinstance(author, dict):
        return author
    return (
        author.get("display_name")
        or author.get("name")
        or author.get("handle")
        or author.get("id")
    )


def _read_mail(ref, *, since, limit):
    try:
        from correspond import tools as correspond_tools
    except ImportError as error:
        raise RuntimeError(
            "Email sources read mail through the 'correspond' package. "
            "Install it with: pip install 'keeptabs[mail]', then run `correspond requirements email`."
        ) from error
    return correspond_tools.read(ref, since=since, limit=limit)


def _mail_since(cursor, *, now) -> str | None:
    """When to read mail from: :data:`EMAIL_OVERLAP_DAYS` before the cursor. ``None``, as
    on a first fetch, for a cursor in the future: it says nothing about what was read.

    >>> now = to_datetime('2026-01-08')
    >>> _mail_since('2026-01-07T00:00:00+00:00', now=now)
    '2026-01-04T00:00:00+00:00'
    >>> _mail_since('2027-01-07T00:00:00+00:00', now=now), _mail_since(None, now=now)
    (None, None)
    """
    if not cursor or to_datetime(cursor) > now:
        return None
    return isoformat(to_datetime(cursor) - timedelta(days=EMAIL_OVERLAP_DAYS))


def fetch_email(source, *, state, http_get=None, read_mail=_read_mail, now=utcnow):
    """Newsletter issues in the inbox, from ``source['sender']`` (all mail if empty).

    Each message becomes one item, carrying the links found in its body. The cursor is
    the date of the newest message seen, never later than now, and each fetch looks
    :data:`EMAIL_OVERLAP_DAYS` back from it: that date is the sender's, so it can be
    wrong, and mail can arrive late. The engine stores each message once.
    """
    now = now()
    since = _mail_since(state.get("since"), now=now)
    result = read_mail(
        f"email:{source.get('sender') or ''}",
        since=since,
        limit=source["max_items"],
    )
    if isinstance(result, dict) and not result.get("ok", True):
        raise RuntimeError(
            f"Reading mail failed: {result.get('summary') or result.get('error') or result}"
        )
    messages = result.get("messages", []) if isinstance(result, dict) else result
    items = []
    newest = to_datetime(state["since"]) if since else None
    for message in messages:
        native = message.get("native") or {}
        body = message.get("body") or message.get("text") or ""
        sent_at = message.get("sent_at")
        subject = strip_html(native.get("subject") or "") or "(no subject)"
        # a message with no id is identified by what it is, not lumped with the others
        message_id = str(message.get("id") or "").strip("<>") or item_id(
            f"{subject}|{sent_at}|{body[:200]}"
        )
        items.append(
            {
                "url": f"mid:{message_id}",
                "title": subject,
                "summary": strip_html(message.get("text") or body)[:2000],
                "published": sent_at,
                "author": _author_name(message.get("author")),
                "guid": message.get("id"),
                "links": extract_links(native.get("html") or body)[:200],
            }
        )
        if sent_at:
            sent = min(to_datetime(sent_at), now)
            newest = max(newest or sent, sent)
    return items, {**state, "since": isoformat(newest) if newest else None}


DEFAULT_FETCHERS = {
    "feed": fetch_feed,
    "arxiv": fetch_arxiv,
    "github_releases": fetch_github_releases,
    "hackernews": fetch_hackernews,
    "news_search": fetch_news_search,
    "email": fetch_email,
}


def _add_scholarly_kinds():
    from keeptabs.scholarly import SCHOLARLY_FETCHERS

    DEFAULT_FETCHERS.update(SCHOLARLY_FETCHERS)


def _add_page_kind():
    from keeptabs.pages import fetch_page

    DEFAULT_FETCHERS["page"] = fetch_page


_add_scholarly_kinds()
_add_page_kind()
