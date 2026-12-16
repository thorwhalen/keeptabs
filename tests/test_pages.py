"""The ``page`` source kind: a web page with no feed, kept as one item per version."""

import pytest

from keeptabs import normalize_spec, spec_store, tick, watch_mall
from keeptabs.digest import whats_new
from keeptabs.fetchers import DEFAULT_FETCHERS, Response
from keeptabs.pages import describe_change, fetch_page, page_lines
from keeptabs.util import to_datetime

T0 = to_datetime("2026-01-07T09:00:00+00:00")
URL = "https://vendor.example.org/pricing"

V1 = b"""<html><head><title>Pricing</title><script>var t=1</script></head>
<body><p>Updated 2026-01-07</p><h1>Plans</h1><ul><li>Pro: 10 $</li><li>Team: 20 $</li></ul></body></html>"""
V1_RELOAD = V1.replace(b"Updated 2026-01-07", b"Updated 2026-01-08").replace(
    b"t=1", b"t=2"
)
V2 = V1_RELOAD.replace(b"Pro: 10 $", b"Pro: 12 $")


class Page:
    """An ``http_get`` serving one page whose body the test changes."""

    def __init__(self, body):
        self.body, self.calls = body, []

    def __call__(self, url, *, etag=None, last_modified=None, timeout=None):
        self.calls.append(url)
        assert url == URL, f"unexpected request: {url}"
        return Response(200, self.body, {})


SOURCE = {"kind": "page", "url": URL, "ignore": ["^Updated "], "keep_all": True}


def test_page_is_a_default_kind():
    assert DEFAULT_FETCHERS["page"] is fetch_page


def test_first_capture_then_nothing_until_the_text_changes():
    web = Page(V1)
    items, state = fetch_page(SOURCE, state={}, http_get=web)
    assert [i["title"] for i in items] == ["Pricing (first capture)"]
    assert "Pro: 10 $" in items[0]["summary"] and "var t" not in items[0]["summary"]

    web.body = V1_RELOAD  # only an ignored line and a script changed
    items, state = fetch_page(SOURCE, state=state, http_get=web)
    assert items == []

    web.body = V2
    items, state = fetch_page(SOURCE, state=state, http_get=web)
    (item,) = items
    assert item["title"] == "Pricing changed"
    assert item["summary"] == "Added: Pro: 12 $ | Removed: Pro: 10 $"
    assert item["url"] == URL and item["key"].startswith(f"page:{URL}@")
    assert item["extra"]["previous_version"] != item["extra"]["version"]


def test_without_ignore_a_changing_date_is_a_change():
    source = {k: v for k, v in SOURCE.items() if k != "ignore"}
    _, state = fetch_page(source, state={}, http_get=Page(V1))
    items, _ = fetch_page(source, state=state, http_get=Page(V1_RELOAD))
    assert items and "Updated 2026-01-08" in items[0]["summary"]


def test_a_not_modified_reply_adds_nothing():
    def not_modified(url, *, etag=None, last_modified=None, timeout=None):
        return Response(304)

    items, state = fetch_page(
        SOURCE, state={"version": "x", "etag": "e"}, http_get=not_modified
    )
    assert items == [] and state["version"] == "x"


def test_a_tick_keeps_each_version_once(rootdir):
    spec_store(rootdir)["vendor"] = {
        "id": "vendor",
        "title": "A vendor",
        "keywords": ["pricing"],
        "sources": [{**SOURCE, "id": "pricing", "cadence": "1h"}],
    }
    web = Page(V1)
    tick(rootdir=rootdir, http_get=web, now=T0)
    web.body = V1_RELOAD
    tick(rootdir=rootdir, http_get=web, now=T0.replace(hour=11), force=True)
    web.body = V2
    tick(rootdir=rootdir, http_get=web, now=T0.replace(hour=13), force=True)
    titles = sorted(
        i["title"] for i in watch_mall("vendor", rootdir=rootdir)["items"].values()
    )
    assert titles == ["Pricing (first capture)", "Pricing changed"]
    assert len(web.calls) == 3
    spec = normalize_spec(spec_store(rootdir)["vendor"])
    news = whats_new(
        spec, watch_mall("vendor", rootdir=rootdir), since="1d", now=T0.replace(hour=14)
    )
    assert "Pricing changed" in str(news)


def test_page_lines_keeps_escaped_tags_as_text_and_drops_comments():
    assert page_lines("<!-- hidden --><p>a &lt;script&gt; b</p>") == ["a <script> b"]


@pytest.mark.parametrize("old, new", [([], ["a"]), (["a"], []), (["a"], ["a"])])
def test_describe_change_edges(old, new):
    d = describe_change(old, new)
    assert d["added"] == [x for x in new if x not in old]
    assert d["removed"] == [x for x in old if x not in new]
