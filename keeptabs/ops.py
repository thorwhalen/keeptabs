"""The EPO Open Patent Services (OPS 3.2) client that keeptabs' patent parts share.

OPS needs a free registration (developers.epo.org): ``EPO_OPS_KEY`` and
``EPO_OPS_SECRET`` from the environment (``env=``) buy an OAuth access token, and
only the token call ever sees them. Every request goes through an injected
``http_get`` (the contract of :mod:`keeptabs.fetchers`), so tests pass a fake and no
network is touched.

Two users today: the ``epo_ops`` watch source (:func:`keeptabs.scholarly.fetch_epo_ops`,
a search for what is new) and the lookup by number (:mod:`keeptabs.patents`, legal
events and families). OPS's JSON is a transcription of its XML: a one-element list
arrives as the element itself (:func:`aslist`), text sits under ``$`` and attributes
under ``@``.
"""

import base64
import json

from keeptabs.fetchers import check_reply, http_reply

OPS_API = "https://ops.epo.org/3.2"
EPO_OPS_TOKEN_API = f"{OPS_API}/auth/accesstoken"
OPS_REST_API = f"{OPS_API}/rest-services"
ESPACENET_URL = "https://worldwide.espacenet.com/patent/search"


def aslist(value):
    """OPS's JSON turns a one-element collection into the element itself."""
    return value if isinstance(value, list) else [] if value is None else [value]


def ops_token(http_get, env) -> str:
    """An OPS access token (OAuth client credentials), from ``EPO_OPS_KEY`` and
    ``EPO_OPS_SECRET``. Neither appears in an error message."""
    key, secret = env.get("EPO_OPS_KEY"), env.get("EPO_OPS_SECRET")
    if not (key and secret):
        raise RuntimeError(
            "epo_ops needs EPO_OPS_KEY and EPO_OPS_SECRET in the environment "
            "(register an application at developers.epo.org)"
        )
    basic = base64.b64encode(f"{key}:{secret}".encode()).decode()
    reply = http_reply(
        EPO_OPS_TOKEN_API,
        http_get,
        headers={
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data=b"grant_type=client_credentials",
    )
    check_reply(reply, EPO_OPS_TOKEN_API, hint=": check EPO_OPS_KEY and EPO_OPS_SECRET")
    token = json.loads(reply.body).get("access_token")
    if not token:
        raise RuntimeError("the EPO OPS token reply holds no access_token")
    return token


def ops_text(node) -> str:
    """The ``$`` text of an OPS JSON node (or the first of several)."""
    node = aslist(node)[0] if node else None
    return (node or {}).get("$", "") if isinstance(node, dict) else ""


def ops_date(compact) -> str | None:
    """``20261203`` as ``2026-12-03``."""
    if compact and len(compact) == 8 and compact.isdigit():
        return f"{compact[:4]}-{compact[4:6]}-{compact[6:]}"
    return None


def ops_pick(nodes, lang="en") -> dict:
    """The ``lang`` node of an OPS JSON collection, else its first, else ``{}``."""
    nodes = aslist(nodes)
    return next((n for n in nodes if n.get("@lang") == lang), nodes[0] if nodes else {})


def ops_json(path, *, http_get, env, token=None):
    """The JSON reply of ``GET {OPS_REST_API}/{path}``, or ``None`` when OPS answers
    404 (its way of saying "no such document" and "no hit"). ``token`` reuses an
    access token across calls; without one a token call is made first. Any other
    refusal (quota, credentials, a malformed number) is an error naming the host."""
    token = token or ops_token(http_get, env)
    url = f"{OPS_REST_API}/{path}"
    reply = http_reply(
        url,
        http_get,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
    )
    if reply.status == 404:
        return None
    check_reply(reply, url)
    return json.loads(reply.body)
