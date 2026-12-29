"""News that a source has is never skipped without a word."""

from functools import partial

import pytest

from keeptabs import memory_mall, tick
from keeptabs.fetchers import Response, fetch_email
from keeptabs.util import isoformat, item_id, to_datetime

T0 = to_datetime("2026-01-07T09:00:00+00:00")
PAGE = "https://tool.example.org/changelog"


def _day(number):
    return to_datetime(f"2026-01-{number:02d}T09:00:00+00:00")


def _watch(*sources):
    return {"id": "w", "title": "W", "sources": [{"keep_all": True, "cadence": "1d", **s} for s in sources]}


def _titles(mall):
    return sorted(item["title"] for item in mall["items"].values())


# --- mail: the cursor is a date that the sender wrote


class Mailbox:
    """Messages as ``correspond`` gives them: on or after ``since``, the newest ``limit``, oldest first."""

    def __init__(self):
        self.messages = []

    def add(self, name, sent):
        self.messages.append({"id": f"<{name}@example.org>", "sent_at": isoformat(sent), "text": name, "native": {"subject": name}})

    def read(self, ref, *, since, limit):
        found = [m for m in self.messages if since is None or to_datetime(m["sent_at"]) >= to_datetime(since)]
        return {"ok": True, "messages": sorted(found, key=lambda m: m["sent_at"])[-limit:]}


def _read(mailbox, mall, now, **source):
    fetch = partial(fetch_email, read_mail=mailbox.read, now=lambda: now)
    result = tick(
        specs={"w": _watch({"kind": "email", "id": "mail", "sender": "news@example.org", **source})},
        malls=lambda _: mall, fetchers={"email": fetch}, now=now, force=True, on_digest_due=False,
    )  # fmt: skip
    assert result["ok"], result["failures"]
    return result["items_kept"]


def test_a_message_dated_in_the_future_does_not_stop_the_mail():
    mailbox, mall = Mailbox(), memory_mall()
    mailbox.add("one", _day(6))
    mailbox.add("from next year", to_datetime("2027-01-06"))
    assert _read(mailbox, mall, _day(7)) == 2
    mailbox.add("two", _day(8))
    assert _read(mailbox, mall, _day(8)) == 1
    assert _titles(mall) == ["from next year", "one", "two"]


def test_a_message_that_arrives_late_is_read():
    mailbox, mall = Mailbox(), memory_mall()
    mailbox.add("newest", _day(7))
    _read(mailbox, mall, _day(7))
    mailbox.add("late", _day(5))
    assert _read(mailbox, mall, _day(8)) == 1
    assert _read(mailbox, mall, _day(9)) == 0  # the overlap delivers nothing twice


def test_a_stored_cursor_from_the_future_is_left_behind_and_nothing_is_delivered_twice():
    mailbox, mall = Mailbox(), memory_mall()
    mailbox.add("one", _day(6))
    mailbox.add("from next year", to_datetime("2027-01-06"))
    _read(mailbox, mall, _day(7))
    mall["state"]["source--mail"]["cursor"]["since"] = "2027-01-06T00:00:00+00:00"  # as earlier versions kept it
    mailbox.add("missed", _day(8))
    mailbox.add("new", _day(20))
    assert _read(mailbox, mall, _day(20)) == 2
    assert to_datetime(mall["state"]["source--mail"]["cursor"]["since"]) <= _day(20)
    assert _read(mailbox, mall, _day(21)) == 0


def test_a_mailbox_with_nothing_in_it_keeps_no_cursor():
    mailbox, mall = Mailbox(), memory_mall()
    assert _read(mailbox, mall, _day(7)) == 0
    assert mall["state"]["source--mail"]["cursor"] == {"since": None}


# --- feeds: several entries that link to one page


def _entry(version, *, link=None, guid=True, title=None):
    link = link or f"{PAGE}#{version}"
    guid = f"<guid isPermaLink='false'>{version if guid is True else guid}</guid>" if guid else ""
    return f"<item><title>{title or version}</title><link>{link}</link>{guid}<pubDate>{ {'v1': 'Mon, 05', 'v2': 'Tue, 06', 'v3': 'Wed, 07'}[version] } Jan 2026 09:00:00 GMT</pubDate></item>"


def _rss(*entries):
    return f"<rss version='2.0'><channel><title>t</title>{''.join(entries)}</channel></rss>".encode()


def _fetch(mall, *bodies, now=T0):
    """One run over one feed per body; the feeds are named ``feed0``, ``feed1``..."""
    web = {f"https://feeds.example.org/{n}": body for n, body in enumerate(bodies)}
    spec = _watch(*({"kind": "feed", "id": f"feed{n}", "url": url} for n, url in enumerate(web)))
    return tick(
        specs={"w": spec}, malls=lambda _: mall, now=now, force=True, on_digest_due=False,
        http_get=lambda url, **_: Response(200, web[url], {"content-type": "text/html; charset=utf-8"}),
    )  # fmt: skip


@pytest.mark.parametrize("guid", [True, False, PAGE], ids=["guid", "no guid", "one guid for all"])
def test_every_entry_of_a_one_page_changelog_is_an_item(guid):
    mall = memory_mall()
    v1, v2, v3 = (_entry(v, guid=guid) for v in ("v1", "v2", "v3"))
    assert _fetch(mall, _rss(v2, v1))["items_kept"] == 2
    assert {i["url"] for i in mall["items"].values()} == {f"{PAGE}#v1", f"{PAGE}#v2"}
    assert _fetch(mall, _rss(v3, v2, v1))["items_kept"] == 1
    assert _fetch(mall, _rss(v3))["items_kept"] == 0
    assert _titles(mall) == ["v1", "v2", "v3"]


@pytest.mark.parametrize("guid", [True, False, PAGE], ids=["guid", "no guid", "one guid for all"])
def test_a_feed_that_shows_one_entry_at_a_time_loses_none(guid):
    mall = memory_mall()
    kept = [_fetch(mall, _rss(_entry(v, guid=guid)))["items_kept"] for v in ("v1", "v1", "v2", "v2", "v3")]
    assert kept == [1, 0, 1, 0, 1]
    assert _fetch(mall, _rss(*(_entry(v, guid=guid) for v in ("v3", "v2", "v1"))))["items_kept"] == 0


@pytest.mark.parametrize("store", ["items", "dropped"])
@pytest.mark.parametrize("guid", [True, False, PAGE], ids=["guid", "no guid", "one guid for all"])
def test_an_entry_already_in_an_old_store_is_not_delivered_again(guid, store):
    mall = memory_mall()
    old = {"id": item_id(PAGE), "url": PAGE, "title": "v2", "published": "2026-01-06T09:00:00+00:00", "guid": {True: "v2", False: None}.get(guid, guid), "source": "feed0", "acquired": isoformat(T0)}  # fmt: skip
    mall[store][item_id(PAGE)] = old
    _fetch(mall, _rss(*(_entry(v, guid=guid) for v in ("v3", "v2", "v1"))))
    assert mall[store][item_id(PAGE)] == old
    assert sorted(i["title"] for i in mall["items"].values() if i is not old and i != old) == ["v1", "v3"]


def test_a_changelog_is_complete_when_another_source_linked_its_page_first():
    mall = memory_mall()
    story = _entry("v1", link=PAGE, guid="story", title="A story about the tool")
    assert _fetch(mall, _rss(story), _rss(_entry("v2"), _entry("v1")))["items_kept"] == 3


def test_one_page_is_still_one_item_across_sources():
    mall = memory_mall()
    plain = _entry("v1", link="https://blog.example.org/post", guid="a")
    anchored = _entry("v1", link="https://blog.example.org/post/#comments", guid="b", title="The same post")
    assert _fetch(mall, _rss(plain), _rss(anchored))["items_kept"] == 1
    assert list(mall["items"]) == [item_id("https://blog.example.org/post")]


# --- feeds: a reply that is not a feed


@pytest.mark.parametrize("body", [b"<!doctype html><html><head><title>Moved</title></head><body><p>Hello</p></body></html>", b"", b'{"error": "gone"}'])
def test_a_reply_that_is_not_a_feed_is_a_failure(body):
    mall = memory_mall()
    result = _fetch(mall, body)
    assert "feeds.example.org answered with something that is not a feed" in result["failures"][0]["error"]
    assert mall["state"]["source--feed0"]["failures"] == 1


@pytest.mark.parametrize("body", [_rss(), b"<feed xmlns='http://www.w3.org/2005/Atom'><title>t</title></feed>", b"<rss version='2.0'><channel><title>cut"])
def test_a_feed_with_no_entry_is_not_a_failure(body):
    assert _fetch(memory_mall(), body)["ok"]


def test_a_page_that_is_not_a_feed_is_not_vouched_for_by_not_modified():
    mall, sent = memory_mall(), []

    def web(url, *, etag=None, last_modified=None, **_):
        sent.append(etag)
        return Response(304) if etag == "page" else Response(200, b"<html><p>Moved</p></html>", {"etag": "page"})

    spec = _watch({"kind": "feed", "id": "blog", "url": "https://feeds.example.org/0"})
    mall["state"]["source--blog"] = {"cursor": {"etag": "page", "last_modified": None}, "failures": 0}  # as earlier versions kept it
    for _ in range(2):
        assert not tick(specs={"w": spec}, malls=lambda _: mall, http_get=web, now=T0, force=True, on_digest_due=False)["ok"]
    assert sent == [None, None]
