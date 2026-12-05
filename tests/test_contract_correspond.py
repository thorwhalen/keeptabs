"""Consumer-driven contract: what keeptabs expects of ``correspond.tools``.

keeptabs reads newsletters with ``tools.read(ref, since=, limit=)`` and delivers digests
with ``tools.send(ref, text, title=, dry_run=)`` (see ``fetchers._read_mail`` and
``digest._send_with_correspond``). These tests pin exactly those two calls, so a change in
correspond that would break keeptabs fails here, not in a scheduled run. Skipped when the
optional ``correspond`` package is not installed (the ``mail`` extra).
"""

import inspect

import pytest

tools = pytest.importorskip("correspond.tools")

from keeptabs import digest, fetchers  # noqa: E402


def _missing(fn, *keywords):
    params = inspect.signature(fn).parameters
    if any(p.kind is p.VAR_KEYWORD for p in params.values()):
        return []
    return [k for k in keywords if k not in params]


def _positional(fn, n):
    params = list(inspect.signature(fn).parameters.values())[:n]
    return len(params) == n and all(
        p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD) for p in params
    )


def test_read_takes_a_ref_and_the_since_and_limit_keywords():
    assert _positional(tools.read, 1)
    assert _missing(tools.read, "since", "limit") == []


def test_send_takes_a_ref_a_text_and_the_title_and_dry_run_keywords():
    assert _positional(tools.send, 2)
    assert _missing(tools.send, "title", "dry_run") == []


def test_keeptabs_forwards_to_those_functions(monkeypatch):
    calls = {}

    def read(ref, *, since=None, limit=None):
        calls["read"] = (ref, since, limit)
        return {"ok": True}

    def send(ref, text, *, title=None, dry_run=False, **_):
        calls["send"] = (ref, text, title, dry_run)
        return {"ok": True}

    monkeypatch.setattr(tools, "read", read)
    monkeypatch.setattr(tools, "send", send)
    fetchers._read_mail("email:inbox", since="2026-01-01", limit=5)
    digest._send_with_correspond("email:a@example.org", "body", title="T", dry_run=True)
    assert calls["read"] == ("email:inbox", "2026-01-01", 5)
    assert calls["send"] == ("email:a@example.org", "body", "T", True)
