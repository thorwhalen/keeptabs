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
and asked for in OPS's ``epodoc`` form, the country code and the digits; a kind
code given with the number only narrows which family member is "the" document.

What this does not do: say where a patent is *in force*. The events are the offices'
own reports, late and incomplete for some countries (US maintenance fees, for
one, are not in INPADOC reliably); a reader draws that conclusion, with the events
in hand. The field mapping of a legal event (``L001EP`` country, ``L007EP`` date)
follows the OPS documentation; it was written without a live call.
"""

import os
import re

from keeptabs.fetchers import http_get as _http_get
from keeptabs.ops import aslist, ops_date, ops_json, ops_text

_NUMBER_RE = re.compile(r"^([A-Z]{2})\s*(\d[\d\s,./-]*?)\s*([A-Z]\d?)?$")


def parse_number(number: str) -> dict:
    """``{'country', 'number', 'kind'}`` of a publication number, read leniently.

    >>> parse_number('EP 3 155 608 B1')
    {'country': 'EP', 'number': '3155608', 'kind': 'B1'}
    >>> parse_number('us9,741,327')
    {'country': 'US', 'number': '9741327', 'kind': None}
    """
    match = _NUMBER_RE.match((number or "").strip().upper())
    if not match:
        raise ValueError(
            f"Not a publication number: {number!r} (expected a country code and "
            "digits, such as EP3155608 or US9741327B2)."
        )
    country, digits, kind = match.groups()
    return {"country": country, "number": re.sub(r"\D", "", digits), "kind": kind}


def _docdb(reference) -> dict:
    """The ``docdb`` document id of a publication or application reference."""
    ids = aslist((reference or {}).get("document-id"))
    return next((i for i in ids if i.get("@document-id-type") == "docdb"), {})


def _event(legal, default_country) -> dict:
    """One INPADOC legal event, from an ``ops:legal`` node."""
    pre = legal.get("ops:pre") or {}
    date = ops_date(ops_text(legal.get("ops:L007EP"))) or ops_date(
        pre.get("@date") if isinstance(pre, dict) else None
    )
    return {
        "date": date,
        "country": ops_text(legal.get("ops:L001EP")) or default_country,
        "code": legal.get("@code", ""),
        "description": (legal.get("@desc") or "").strip().rstrip(":").strip(),
        "influence": legal.get("@infl") or None,
    }


def _member(node) -> dict:
    """A family member: its publication, application and legal events."""
    publication = _docdb(node.get("publication-reference"))
    application = _docdb(node.get("application-reference"))
    country = ops_text(publication.get("country"))
    events = [_event(legal, country) for legal in aslist(node.get("ops:legal"))]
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
    members = [_member(m) for m in aslist(family_node.get("ops:family-member"))]
    family_id = next(
        (
            m.get("@family-id")
            for m in aslist(family_node.get("ops:family-member"))
            if m.get("@family-id")
        ),
        None,
    )
    return parsed, family_id, members


def _event_key(event) -> tuple:
    """What makes two reports one event (an A1 and its B1 can both carry it)."""
    return (event["date"], event["country"], event["code"])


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

    Returns ``{'number', 'family_id', 'events', 'family'}``: ``events`` are the
    document's own (every member with its number when no kind code narrows it,
    oldest first), each ``{'date', 'country', 'code', 'description', 'influence'}``
    (``influence`` is INPADOC's ``+`` or ``-``, the event's effect on the right);
    ``family`` lists every member with its own ``events``.
    """
    parsed, family_id, members = _family_reply(
        number, http_get=http_get, env=env, token=token, legal=True
    )
    epodoc = parsed["country"] + parsed["number"]
    own = [
        m
        for m in members
        if m["number"] == epodoc and (not parsed["kind"] or m["kind"] == parsed["kind"])
    ]
    return {
        "number": epodoc + (parsed["kind"] or ""),
        "family_id": family_id,
        "events": sorted(
            {_event_key(e): e for m in own for e in m["events"]}.values(),
            key=lambda e: e["date"] or "",
        ),
        "family": sorted(members, key=lambda m: m["published"] or ""),
    }
