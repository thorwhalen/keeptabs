"""Watching a plain web page that has no feed: a pricing page, a changelog, a docs page.

The ``page`` source kind fetches one URL, reduces it to its readable lines, and keeps an
item each time those lines change: the first capture, then one item per new version,
whose summary says which lines were added and which were removed. Its state keeps the
validators of the last reply, the hash of the last version and its lines, so a change
is told from a reload.

A page is noisier than a feed: a date, a counter or a token in it changes at every
load. ``ignore`` (a regular expression, or a list of them) drops the lines it matches
before anything is compared::

    {"kind": "page", "url": "https://example.org/pricing", "ignore": ["^Updated ", "\\\\d+ users online"]}

Everything a page returns was written by other people: it is data, and it is escaped
again where it is rendered (:mod:`keeptabs.digest`).
"""

import difflib
import hashlib
import re
from html import unescape

#: elements whose text is never what a reader of the page sees
_INVISIBLE_RE = re.compile(
    r"<(script|style|noscript|template|svg|head)\b[^>]*>.*?</\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
#: tags that end a line of text where a browser would
_BLOCK_RE = re.compile(
    r"<\s*/?\s*(p|div|section|article|header|footer|main|aside|nav|li|ul|ol|dl|dt|dd|"
    r"tr|td|th|table|h[1-6]|br|hr|blockquote|pre|figure|figcaption|summary|details)\b[^>]*>",
    re.IGNORECASE,
)
_TAG_RE = re.compile(r"<[^>]+>")
_TITLE_RE = re.compile(r"<title\b[^>]*>(.*?)</title\s*>", re.IGNORECASE | re.DOTALL)
_SPACE_RE = re.compile(r"[ \t\r\f\v\xa0]+")

#: what a page item's summary may hold, in characters
MAX_SUMMARY_CHARS = 2000
#: the lines of the last version kept in the source's state, to describe the next change
MAX_STATE_LINES = 5000


def page_title(html: str, default: str = "") -> str:
    """The text of a page's ``<title>``, or ``default``.

    >>> page_title('<html><head><title> Pricing &amp; plans </title></head></html>')
    'Pricing & plans'
    >>> page_title('<p>no title</p>', 'https://example.org')
    'https://example.org'
    """
    match = _TITLE_RE.search(html or "")
    if not match:
        return default
    text = _SPACE_RE.sub(" ", unescape(_TAG_RE.sub(" ", match.group(1)))).strip()
    return text or default


def page_lines(html: str, *, ignore=()) -> list:
    """The readable lines of a page, as a browser would break them, without the
    lines that match one of the ``ignore`` patterns.

    Scripts, styles, the head and comments are dropped first; entities are decoded
    after the tags are removed, so an escaped tag stays text.

    >>> page_lines('<head><title>T</title></head><h1>Plans</h1><p>Pro: 10&nbsp;$</p><script>x=1</script>')
    ['Plans', 'Pro: 10 $']
    >>> page_lines('<p>Updated today</p><p>Pro: 10 $</p>', ignore=['^Updated'])
    ['Pro: 10 $']
    >>> page_lines('<p>a &lt;b&gt; c</p>')
    ['a <b> c']
    """
    text = _COMMENT_RE.sub(" ", html or "")
    text = _INVISIBLE_RE.sub(" ", text)
    text = _BLOCK_RE.sub("\n", text)
    text = _TAG_RE.sub(" ", text)
    patterns = [re.compile(p) for p in _as_list(ignore)]
    lines = []
    for raw in unescape(text).split("\n"):
        line = _SPACE_RE.sub(" ", raw).strip()
        if line and not any(p.search(line) for p in patterns):
            lines.append(line)
    return lines


def lines_hash(lines) -> str:
    """A short, stable fingerprint of a version of a page.

    >>> lines_hash(['a', 'b']) == lines_hash(['a', 'b']) != lines_hash(['a', 'c'])
    True
    """
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]


def describe_change(old_lines, new_lines, *, max_chars=MAX_SUMMARY_CHARS) -> dict:
    """What changed between two versions of a page: the lines added and removed, and
    a summary of both cut to ``max_chars``.

    >>> d = describe_change(['Pro: 10 $', 'Team: 20 $'], ['Pro: 12 $', 'Team: 20 $'])
    >>> d['added'], d['removed']
    (['Pro: 12 $'], ['Pro: 10 $'])
    >>> d['summary']
    'Added: Pro: 12 $ | Removed: Pro: 10 $'
    """
    added, removed = [], []
    matcher = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
    for op, a0, a1, b0, b1 in matcher.get_opcodes():
        if op in ("replace", "delete"):
            removed.extend(old_lines[a0:a1])
        if op in ("replace", "insert"):
            added.extend(new_lines[b0:b1])
    parts = []
    if added:
        parts.append("Added: " + " / ".join(added))
    if removed:
        parts.append("Removed: " + " / ".join(removed))
    summary = " | ".join(parts) or "Only whitespace or ignored lines changed."
    if len(summary) > max_chars:
        summary = summary[: max_chars - 1].rstrip() + "…"
    return {"added": added, "removed": removed, "summary": summary}


def fetch_page(source, *, state, http_get):
    """One web page at ``source['url']``: an item for its first capture, then one per
    change of its readable lines (``source['ignore']`` drops noisy lines first).

    The item's ``key`` names the version (``page:<url>@<hash>``), so each version is
    stored once and a reload of the same version adds nothing.
    """
    from keeptabs.fetchers import _conditional_get  # one HTTP path for every kind

    url = source["url"]
    response, new_state = _conditional_get(url, state=state, http_get=http_get)
    if response.status == 304:
        return [], new_state
    html = response.body.decode("utf-8", errors="replace")
    lines = page_lines(html, ignore=source.get("ignore") or ())
    version = lines_hash(lines)
    previous, old_lines = state.get("version"), state.get("lines") or []
    new_state.update(version=version, lines=lines[:MAX_STATE_LINES])
    if version == previous:
        return [], new_state
    title = page_title(html, default=source.get("title") or url)
    if previous is None:
        summary = " / ".join(lines)
        if len(summary) > MAX_SUMMARY_CHARS:
            summary = summary[: MAX_SUMMARY_CHARS - 1].rstrip() + "…"
        item_title, change = f"{title} (first capture)", None
    else:
        change = describe_change(old_lines, lines)
        summary, item_title = change["summary"], f"{title} changed"
    item = {
        "url": url,
        "key": f"page:{url}@{version}",
        "title": item_title,
        "summary": summary,
        "published": response.headers.get("last-modified"),
        "guid": f"page:{url}@{version}",
        "extra": {
            "version": version,
            "previous_version": previous,
            "lines": len(lines),
            **(
                {"added": len(change["added"]), "removed": len(change["removed"])}
                if change
                else {}
            ),
        },
    }
    return [item], new_state


def _as_list(value) -> list:
    if not value:
        return []
    return [value] if isinstance(value, str) else list(value)
