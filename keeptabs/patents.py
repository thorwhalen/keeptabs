"""A patent's family and legal events, by publication number (EPO OPS, INPADOC).

>>> from keeptabs.patents import legal_status, family  # doctest: +SKIP
>>> legal_status('EP1000000')['events'][:1]  # doctest: +SKIP
[{'date': '2001-01-17', 'country': 'EP', 'code': 'AK', 'influence': '+', ...}]

The watch sources of :mod:`keeptabs.scholarly` follow what is newly *published*;
this module answers what happened to a document you already know: its INPADOC
family (every publication that shares its priorities) and the legal events the
offices reported for each member (grant, lapse, fee paid, opposition, withdrawal).
One OPS call per number: ``family/publication/epodoc/<number>/legal`` returns both.

Numbers are read leniently (``EP 3 155 608 B1``, ``US9,741,327``, ``ep3155608``)
and asked for in OPS's ``epodoc`` form, the country code and the digits as written;
a kind code given with the number only narrows which family member is "the"
document.

What this does not do: say where a patent is *in force*. The events are the offices'
own reports, late and incomplete for some countries (US maintenance fees, for
one, are not in INPADOC reliably); a reader draws that conclusion, with the events
in hand. The field mapping of a legal event (``L001EP`` office, ``L501EP`` state,
``L502EP`` effective date, ``L007EP`` publication date) follows the INPADOC field
list; it was written without a live call.
"""

import os
import re

from keeptabs.fetchers import http_get as _http_get
from keeptabs.ops import aslist, ops_date, ops_json, ops_text

_NUMBER_RE = re.compile(
    r"^([A-Z]{2})[\s-]*(RE|PP|D|H|T)?[\s-]*(\d[\d\s,./-]*?)[\s.-]*([A-Z]\d?)?$"
)


def parse_number(number: str) -> dict:
    """``{'country', 'number', 'kind'}`` of a publication number, read leniently.

    >>> parse_number('EP 3 155 608 B1')
    {'country': 'EP', 'number': '3155608', 'kind': 'B1'}
    >>> parse_number('us9,741,327')
    {'country': 'US', 'number': '9741327', 'kind': None}
    >>> parse_number('US RE45123 E')
    {'country': 'US', 'number': 'RE45123', 'kind': 'E'}

    The digits are kept as written: a format OPS writes differently (a US
    pre-grant publication's year, an old two-digit WO year, a Korean prefix) may
    be reported as unknown, or come back with ``matched: False``.
    """
    match = _NUMBER_RE.match((number or "").strip().rstrip(".,;").upper())
    if not match:
        raise ValueError(
            f"Not a publication number: {number!r} (expected a country code and "
            "digits, such as EP3155608 or US9741327B2)."
        )
    country, series, digits, kind = match.groups()
    number = (series or "") + re.sub(r"\D", "", digits)
    return {"country": country, "number": number, "kind": kind}


def _docdb(reference) -> dict:
    """The ``docdb`` document id of a publication or application reference."""
    ids = aslist((reference or {}).get("document-id"))
    return next((i for i in ids if i.get("@document-id-type") == "docdb"), {})


def _national_blocks(legal) -> list:
    """``(state, effective)`` pairs of an event, each read from one block: the
    event's own fields, else one pair per ``L500EP`` block (one per state)."""
    own = (ops_text(legal.get("ops:L501EP")), ops_text(legal.get("ops:L502EP")))
    blocks = [
        (ops_text(block.get("ops:L501EP")), ops_text(block.get("ops:L502EP")))
        for block in aslist(legal.get("ops:L500EP"))
        if isinstance(block, dict)
    ]
    return [own] if any(own) else [b for b in blocks if any(b)] or [("", "")]


def _events(legal, default_office) -> list:
    """The INPADOC legal events of one ``ops:legal`` node: one, or one per state
    when the node reports a national event for several.

    ``office``: the office that reported it (``L001EP``); ``state``: the country it
    concerns, for a national event such as a lapse or a fee paid (``L501EP``);
    ``effective``: the date it took effect there (``L502EP``); ``date``: the date it
    was published (``L007EP``, else the ``ops:pre`` date). Mapping from the INPADOC
    field list, not yet checked against a recorded OPS reply."""
    pre = legal.get("ops:pre") or {}
    date = ops_date(ops_text(legal.get("ops:L007EP"))) or ops_date(
        pre.get("@date") if isinstance(pre, dict) else None
    )
    common = {
        "date": date,
        "office": ops_text(legal.get("ops:L001EP")) or default_office,
        "code": legal.get("@code", ""),
        "description": (legal.get("@desc") or "").strip().rstrip(":").strip(),
        "influence": legal.get("@infl") or None,
    }
    return [
        {**common, "state": state or None, "effective": ops_date(effective)}
        for state, effective in _national_blocks(legal)
    ]


def _member(node) -> dict:
    """A family member: its publication, application and legal events."""
    publication = _docdb(node.get("publication-reference"))
    application = _docdb(node.get("application-reference"))
    country = ops_text(publication.get("country"))
    events = [
        e for legal in aslist(node.get("ops:legal")) for e in _events(legal, country)
    ]
    return {
        "number": country + ops_text(publication.get("doc-number")),
        "kind": ops_text(publication.get("kind")) or None,
        "published": ops_date(ops_text(publication.get("date"))),
        "application": (
            ops_text(application.get("country"))
            + ops_text(application.get("doc-number"))
        )
        or None,
        "filed": ops_date(ops_text(application.get("date"))),
        "events": sorted(events, key=lambda e: e["date"] or ""),
    }


def _family_reply(number, *, http_get, env, token, legal):
    """``(parsed number, family id, members)`` for one number, ``KeyError`` if OPS knows none."""
    parsed = parse_number(number)
    epodoc = parsed["country"] + parsed["number"]
    path = f"family/publication/epodoc/{epodoc}" + ("/legal" if legal else "")
    reply = ops_json(path, http_get=http_get, env=env, token=token)
    family_node = ((reply or {}).get("ops:world-patent-data") or {}).get(
        "ops:patent-family"
    )
    if not family_node:
        raise KeyError(f"EPO OPS knows no publication {epodoc}")
    nodes = aslist(family_node.get("ops:family-member"))
    family_id = next((n["@family-id"] for n in nodes if n.get("@family-id")), None)
    return parsed, family_id, [_member(n) for n in nodes]


#: The fields that identify an event: what makes two reports one event (an A1 and
#: its B1 can both carry it) and what a watch compares to see a new one. The
#: description is left out, so a reworded text is not a new event.
EVENT_IDENTITY = ("date", "office", "state", "code", "effective")


def event_key(event) -> tuple:
    """The identity of a legal event (:data:`EVENT_IDENTITY`), stable across
    keeptabs versions that add fields to an event."""
    return tuple(event.get(k) for k in EVENT_IDENTITY)


def _strip_events(member) -> dict:
    return {k: v for k, v in member.items() if k != "events"}


def family(number: str, *, http_get=_http_get, env=os.environ, token=None) -> list:
    """The INPADOC family of a publication: one dict per member (``number``, ``kind``,
    ``published``, ``application``, ``filed``), oldest publication first.

    ``KeyError`` when OPS knows no such publication, ``ValueError`` for a string that
    is not a publication number."""
    _, _, members = _family_reply(
        number, http_get=http_get, env=env, token=token, legal=False
    )
    return sorted(
        (_strip_events(m) for m in members), key=lambda m: m["published"] or ""
    )


def legal_status(
    number: str, *, http_get=_http_get, env=os.environ, token=None
) -> dict:
    """The legal events of a publication and of its family, by number.

    Returns ``{'number', 'family_id', 'matched', 'events', 'family'}``: ``events``
    are the document's own (every member with its number, or those whose kind code
    starts with the one given, oldest first), each ``{'date', 'office', 'state',
    'effective', 'code', 'description', 'influence'}`` (``influence`` is INPADOC's
    ``+`` or ``-``, the event's effect on the right); ``family`` lists every member
    with its own ``events``. ``matched`` is ``False`` when no member is the number
    asked for (a format the office renumbers): ``events`` is then empty, and the
    family's events are still there.
    """
    parsed, family_id, members = _family_reply(
        number, http_get=http_get, env=env, token=token, legal=True
    )
    epodoc = parsed["country"] + parsed["number"]
    kind = parsed["kind"] or ""
    own = [
        m
        for m in members
        if m["number"] == epodoc and (m["kind"] or "").startswith(kind)
    ]
    return {
        "number": epodoc + kind,
        "family_id": family_id,
        "matched": bool(own),
        "events": sorted(
            {event_key(e): e for m in own for e in m["events"]}.values(),
            key=lambda e: (e["date"] or "", e["state"] or "", e["code"]),
        ),
        "family": sorted(members, key=lambda m: m["published"] or ""),
    }
