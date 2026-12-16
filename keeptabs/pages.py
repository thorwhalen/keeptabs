"""Watching a plain web page that has no feed: a pricing page, a changelog, a docs page.

The ``page`` source kind fetches one URL, reduces it to its readable lines, and keeps an
item each time those lines change: the first capture, then one item per new version,
whose summary says which lines changed (old → new), were added or were removed. A page
that goes back to an earlier version is a change like any other. Its state keeps the
validators of the last reply, a version counter, the hash of the last version and its
first lines, so a change is told from a reload.

A page is noisier than a feed: a date, a counter or a token in it changes at every
load. ``ignore`` (a regular expression, or a list of them in the YAML; on the command
line one expression, joined with ``|``) drops the lines it matches before anything is
compared::

    {"kind": "page", "url": "https://example.org/pricing", "ignore": ["^Updated ", "\\\\d+ users online"]}

Changing ``ignore`` starts a new baseline silently: the next fetch records the page as
it now reads, and reports nothing for it.

A page whose readable text is empty (one rendered by script in the browser) is a
failure of the source, not a version: this kind reads HTML as served.

Everything a page returns was written by other people: it is data, and it is escaped
again where it is rendered (:mod:`keeptabs.digest`).
"""

import difflib
import hashlib
import re
from html import unescape

from keeptabs.util import canonical_url

# a tag, with quoted attribute values allowed to hold ``>``
_TAG = r"<(?:[^>\"']|\"[^\"]*\"|'[^']*')*>"
#: elements whose text is never what a reader of the page sees
_INVISIBLE_RE = re.compile(
    r"<(script|style|noscript|template|svg|head)\b(?:[^>\"']|\"[^\"]*\"|'[^']*')*>.*?</\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
#: tags that end a line of text where a browser would
_BLOCK_RE = re.compile(
    r"<\s*/?\s*(?:p|div|section|article|header|footer|main|aside|nav|li|ul|ol|dl|dt|dd|"
    r"tr|td|th|table|h[1-6]|br|hr|blockquote|pre|figure|figcaption|summary|details)\b"
    r"(?:[^>\"']|\"[^\"]*\"|'[^']*')*>",
    re.IGNORECASE,
)
_TAG_RE = re.compile(_TAG)
_TITLE_RE = re.compile(r"<title\b[^>]*>(.*?)</title\s*>", re.IGNORECASE | re.DOTALL)
_SPACE_RE = re.compile(r"[ \t\r\f\v\xa0]+")
_CHARSET_RE = re.compile(r"charset\s*=\s*[\"']?([\w.:-]+)", re.IGNORECASE)
_META_CHARSET_RE = re.compile(
    rb"<meta[^>]+charset\s*=\s*[\"']?([\w.:-]+)", re.IGNORECASE
)

#: what a page item's summary may hold, in characters
MAX_SUMMARY_CHARS = 2000
#: the lines of the last version kept in the source's state, to describe the next change
MAX_STATE_LINES = 5000
#: above this many differing lines, a change is described by set differences, not a diff
MAX_DIFF_LINES = 2000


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


def compile_ignore(ignore) -> list:
    """The ``ignore`` patterns, compiled; a pattern that is not a valid regular
    expression raises ``ValueError`` naming it.

    >>> [p.pattern for p in compile_ignore('^Updated')]
    ['^Updated']
    >>> compile_ignore(['('])
    Traceback (most recent call last):
    ...
    ValueError: ignore: '(' is not a regular expression (missing ), unterminated subpattern at position 0)
    """
    compiled = []
    for pattern in _as_list(ignore):
        if not isinstance(pattern, str):
            raise ValueError(f"ignore: {pattern!r} is not a regular expression string")
        try:
            compiled.append(re.compile(pattern))
        except re.error as error:
            raise ValueError(
                f"ignore: {pattern!r} is not a regular expression ({error})"
            ) from None
    return compiled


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
    >>> page_lines('<p title="a>b" data-x=\\'{"n": "c>1"}\\'>x</p>')
    ['x']
    """
    text = _COMMENT_RE.sub(" ", html or "")
    text = _INVISIBLE_RE.sub(" ", text)
    text = _BLOCK_RE.sub("\n", text)
    text = _TAG_RE.sub(" ", text)
    patterns = compile_ignore(ignore)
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


def _diff(old_lines, new_lines):
    """(changed pairs, added, removed), the common head and tail cut first; past
    :data:`MAX_DIFF_LINES` differing lines, by set differences (no pairs)."""
    head = 0
    while (
        head < min(len(old_lines), len(new_lines))
        and old_lines[head] == new_lines[head]
    ):
        head += 1
    tail = 0
    while (
        tail < min(len(old_lines), len(new_lines)) - head
        and old_lines[-1 - tail] == new_lines[-1 - tail]
    ):
        tail += 1
    old = old_lines[head : len(old_lines) - tail]
    new = new_lines[head : len(new_lines) - tail]
    if len(old) + len(new) > MAX_DIFF_LINES:
        old_set, new_set = set(old), set(new)
        return (
            [],
            [x for x in new if x not in old_set],
            [x for x in old if x not in new_set],
        )
    changed, added, removed = [], [], []
    matcher = difflib.SequenceMatcher(a=old, b=new, autojunk=False)
    for op, a0, a1, b0, b1 in matcher.get_opcodes():
        if op == "replace" and a1 - a0 == b1 - b0:
            changed.extend(zip(old[a0:a1], new[b0:b1]))
            continue
        if op in ("replace", "delete"):
            removed.extend(old[a0:a1])
        if op in ("replace", "insert"):
            added.extend(new[b0:b1])
    return changed, added, removed


def describe_change(old_lines, new_lines, *, max_chars=MAX_SUMMARY_CHARS) -> dict:
    """What changed between two versions of a page: lines changed in place (old, new),
    lines added and lines removed, and a summary with the changes first, cut to
    ``max_chars``.

    >>> d = describe_change(['Pro: 10 $', 'Team: 20 $'], ['Pro: 12 $', 'Team: 20 $'])
    >>> d['changed'], d['added'], d['removed']
    ([('Pro: 10 $', 'Pro: 12 $')], [], [])
    >>> d['summary']
    'Changed: Pro: 10 $ → Pro: 12 $'
    >>> describe_change(['a'], ['a', 'b', 'c'])['summary']
    'Added: b / c'
    """
    changed, added, removed = _diff(list(old_lines), list(new_lines))
    parts = []
    if changed:
        parts.append("Changed: " + " / ".join(f"{a} → {b}" for a, b in changed))
    if added:
        parts.append("Added: " + " / ".join(added))
    if removed:
        parts.append("Removed: " + " / ".join(removed))
    summary = " | ".join(parts) or "Only whitespace or ignored lines changed."
    if len(summary) > max_chars:
        summary = summary[: max_chars - 1].rstrip() + "…"
    return {"changed": changed, "added": added, "removed": removed, "summary": summary}


def decode_page(body: bytes, headers=None) -> str:
    """A page's text: the charset of the ``content-type`` header, else of a
    ``<meta charset>``, else UTF-8; undecodable bytes are replaced.

    >>> decode_page('Café 5€'.encode('cp1252'), {'content-type': 'text/html; charset=windows-1252'})
    'Café 5€'
    >>> decode_page(b'<meta charset="iso-8859-1"><p>caf\\xe9</p>')
    '<meta charset="iso-8859-1"><p>café</p>'
    """
    header = (headers or {}).get("content-type") or ""
    found = _CHARSET_RE.search(header)
    charset = found.group(1) if found else None
    if not charset:
        meta = _META_CHARSET_RE.search(body[:4096])
        charset = meta.group(1).decode("ascii", "ignore") if meta else None
    for candidate in (charset, "utf-8"):
        if not candidate:
            continue
        try:
            return body.decode(candidate, errors="replace")
        except LookupError:  # an unknown charset name
            continue
    return body.decode("utf-8", errors="replace")


def _filters_key(source) -> str:
    return lines_hash([repr(p) for p in _as_list(source.get("ignore"))])


def fetch_page(source, *, state, http_get):
    """One web page at ``source['url']``: an item for its first capture, then one per
    change of its readable lines (``source['ignore']`` drops noisy lines first).

    The item's ``key`` names the change (``page:<canonical url>#<n>@<hash>``, ``n``
    counting the versions seen), so a return to an earlier version is a new item,
    and a reload of the same version adds nothing.
    """
    from keeptabs.fetchers import _conditional_get  # one HTTP path for every kind

    url = source["url"]
    response, new_state = _conditional_get(url, state=state, http_get=http_get)
    if response.status == 304:
        return [], new_state
    html = decode_page(response.body, response.headers)
    lines = page_lines(html, ignore=source.get("ignore") or ())
    if not lines:
        raise RuntimeError(
            f"{url} has no readable text as served (a page rendered by script in the browser?)"
        )
    version, filters = lines_hash(lines), _filters_key(source)
    previous = state.get("version")
    old_lines = state.get("lines") or []
    count = int(state.get("count") or 0)
    new_state.update(
        version=version,
        lines=lines[:MAX_STATE_LINES],
        truncated=len(lines) > MAX_STATE_LINES,
        filters=filters,
        count=count,
    )
    if version == previous:
        return [], new_state
    if previous is not None and state.get("filters", filters) != filters:
        return [], new_state  # ``ignore`` changed: a new baseline, not a change
    new_state["count"] = count + 1
    title = page_title(html, default=source.get("title") or url)
    if previous is None:
        summary = " / ".join(lines)
        if len(summary) > MAX_SUMMARY_CHARS:
            summary = summary[: MAX_SUMMARY_CHARS - 1].rstrip() + "…"
        item_title, change = f"{title} (first capture)", None
    else:
        compared = lines[:MAX_STATE_LINES] if state.get("truncated") else lines
        change = describe_change(old_lines, compared)
        summary, item_title = change["summary"], f"{title} changed"
        if state.get("truncated") and not (
            change["changed"] or change["added"] or change["removed"]
        ):
            summary = f"Changed beyond line {MAX_STATE_LINES} (not described)."
    key = f"page:{canonical_url(url)}#{count + 1}@{version}"
    item = {
        "url": url,
        "key": key,
        "title": item_title,
        "summary": summary,
        "published": response.headers.get("last-modified"),
        "guid": key,
        "extra": {
            "version": version,
            "previous_version": previous,
            "lines": len(lines),
            **(
                {
                    "changed": len(change["changed"]),
                    "added": len(change["added"]),
                    "removed": len(change["removed"]),
                }
                if change
                else {}
            ),
        },
    }
    return [item], new_state


def _as_list(value) -> list:
    if value is None or value == "" or value == []:
        return []
    return [value] if isinstance(value, str) else list(value)
