# keeptabs.fetchers

Acquiring raw items from each kind of source.

A fetcher is a function `fetch(source, *, state, http_get) -> (items, state)`:

- `source` is one normalized source record of a spec,
- `state` is what the fetcher stored last time (validators, cursors),
- `http_get` is the one door to the network, so tests and other HTTP clients
  replace it with a single argument. Its contract: `http_get(url, *, etag=None,
  last_modified=None, timeout=..., headers=None, data=None) -> Response`; a fetcher
  passes `headers` (credentials) or `data` (a POST body) only when it needs them,
  so a replacement that predates them still serves every other kind. A replacement
  must not log those arguments: they can hold a credential,
- `items` are raw item dicts with at least `url` and `title`; an item may
  also carry a `key`, which then identifies it instead of its URL (a watched page
  keeps one item per version of the same URL), or an `entry_url`, its URL with the
  fragment kept, which tells apart the entries of one feed that link to one page.

`DEFAULT_FETCHERS` maps a source kind to its fetcher. Pass your own mapping
to [`keeptabs.engine.tick()`](keeptabs.engine.html.md#keeptabs.engine.tick) to add a kind or replace one. A spec may use any
kind that has a fetcher at run time.

Everything a fetcher returns was written by other people: it is data, and it is
escaped again where it is rendered ([`keeptabs.digest`](keeptabs.digest.html.md#module-keeptabs.digest)).

### Functions

| [`check_reply`](#keeptabs.fetchers.check_reply)(reply, url, \*[, hint])              | Raise for a status other than 200: the error names the host, never the URL (it can carry a key); `Retry-After` and a service's rejection reason are passed on.                                                                                                                                          |
|---------------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`extract_links`](#keeptabs.fetchers.extract_links)(text)                              | The distinct http(s) links in a text, in order of appearance.                                                                                                                                                                                                                                           |
| [`fetch_arxiv`](#keeptabs.fetchers.fetch_arxiv)(source, \*, state[, http_get])       | The newest arXiv papers matching `source['query']` (arXiv query syntax).                                                                                                                                                                                                                                |
| [`fetch_email`](#keeptabs.fetchers.fetch_email)(source, \*, state[, http_get, ...])  | Newsletter issues in the inbox, from `source['sender']` (all mail if empty).                                                                                                                                                                                                                            |
| [`fetch_feed`](#keeptabs.fetchers.fetch_feed)(source, \*, state[, http_get])        | An RSS or Atom feed at `source['url']`.                                                                                                                                                                                                                                                                 |
| [`fetch_github_releases`](#keeptabs.fetchers.fetch_github_releases)(source, \*, state[, ...])  | The releases of the repository `source['repo']` (`owner/name`).                                                                                                                                                                                                                                         |
| [`fetch_hackernews`](#keeptabs.fetchers.fetch_hackernews)(source, \*, state[, http_get])  | The newest Hacker News stories matching `source['query']`.                                                                                                                                                                                                                                              |
| [`fetch_news_search`](#keeptabs.fetchers.fetch_news_search)(source, \*, state[, http_get]) | News articles matching `source['query']`, through Google News RSS.                                                                                                                                                                                                                                      |
| [`http_get`](#keeptabs.fetchers.http_get)(url, \*[, etag, last_modified, ...])    | GET a URL politely: identified, and conditional when validators are known.                                                                                                                                                                                                                              |
| [`http_reply`](#keeptabs.fetchers.http_reply)(url, http_get, \*\*request)           | `http_get(url, **request)` (`request`: extra arguments, passed only when given), with an HTTP error status returned as a reply instead of raised: the stock `http_get` raises on every status but 304, which would hide the headers a service explains itself with (`Retry-After`, a rejection reason). |
| [`strip_html`](#keeptabs.fetchers.strip_html)(text)                                 | Readable text from an HTML fragment, with no tag left in it.                                                                                                                                                                                                                                            |

### Classes

| [`Response`](#keeptabs.fetchers.Response)(status[, body, headers])   | What a fetcher needs from an HTTP exchange.   |
|--------------------------------------------------------------------------------------|-----------------------------------------------|

### *class* keeptabs.fetchers.Response(status, body=b'', headers=dict())

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

What a fetcher needs from an HTTP exchange.

### keeptabs.fetchers.check_reply(reply, url, `*`, hint='')

Raise for a status other than 200: the error names the host, never the URL (it
can carry a key); `Retry-After` and a service’s rejection reason are passed on.

### keeptabs.fetchers.extract_links(text)

The distinct http(s) links in a text, in order of appearance.

```pycon
>>> extract_links('see https://a.example/x, and <a href="https://b.example">b</a>')
['https://a.example/x', 'https://b.example']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)

### keeptabs.fetchers.fetch_arxiv(source, \*, state, http_get=<function http_get>)

The newest arXiv papers matching `source['query']` (arXiv query syntax).

### keeptabs.fetchers.fetch_email(source, \*, state, http_get=None, read_mail=<function \_read_mail>, now=<function utcnow>)

Newsletter issues in the inbox, from `source['sender']` (all mail if empty).

Each message becomes one item, carrying the links found in its body. The cursor is
the date of the newest message seen, never later than now, and each fetch looks
`EMAIL_OVERLAP_DAYS` back from it: that date is the sender’s, so it can be
wrong, and mail can arrive late. The engine stores each message once.

### keeptabs.fetchers.fetch_feed(source, \*, state, http_get=<function http_get>)

An RSS or Atom feed at `source['url']`.

### keeptabs.fetchers.fetch_github_releases(source, \*, state, http_get=<function http_get>)

The releases of the repository `source['repo']` (`owner/name`).

### keeptabs.fetchers.fetch_hackernews(source, \*, state, http_get=<function http_get>)

The newest Hacker News stories matching `source['query']`.

### keeptabs.fetchers.fetch_news_search(source, \*, state, http_get=<function http_get>)

News articles matching `source['query']`, through Google News RSS.

### keeptabs.fetchers.http_get(url, `*`, etag=None, last_modified=None, timeout=30, headers=None, data=None)

GET a URL politely: identified, and conditional when validators are known.

`headers` adds or replaces request headers (an `Authorization` for a service
that needs credentials); `data` (bytes) makes the request a POST with that body,
for the token call of an OAuth service. A fetcher passes either one **only when it
needs it**, so an `http_get` that predates them keeps working for every other kind.

* **Return type:**
  [`Response`](#keeptabs.fetchers.Response)

### keeptabs.fetchers.http_reply(url, http_get, \*\*request)

`http_get(url, **request)` (`request`: extra arguments, passed only when
given), with an HTTP error status returned as a reply instead of raised: the stock
`http_get` raises on every status but 304, which would hide the headers a service
explains itself with (`Retry-After`, a rejection reason).

### keeptabs.fetchers.strip_html(text)

Readable text from an HTML fragment, with no tag left in it.

Entities are decoded before tags are removed, so an escaped tag does not
come back to life.

```pycon
>>> strip_html('<p>Hello&nbsp;<b>world</b></p>')
'Hello world'
>>> strip_html('safe &lt;script&gt;alert(1)&lt;/script&gt; text')
'safe alert(1) text'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
