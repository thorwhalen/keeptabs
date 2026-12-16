"""The ``page`` source kind: a web page with no feed, kept as one item per version."""

import pytest

from keeptabs import normalize_spec, spec_store, tick, watch_mall
from keeptabs.digest import whats_new
from keeptabs.fetchers import DEFAULT_FETCHERS, Response
from keeptabs.pages import MAX_STATE_LINES, describe_change, fetch_page, page_lines
from keeptabs.spec import SpecError, normalize_source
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
    assert item["summary"] == "Changed: Pro: 10 $ → Pro: 12 $"
    assert item["url"] == URL and item["key"].startswith(f"page:{URL}#2@")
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


def _html(lines):
    return (
        "<html><head><title>Log</title></head><body>"
        + "".join(f"<p>{x}</p>" for x in lines)
        + "</body></html>"
    ).encode()


def test_a_return_to_an_earlier_version_is_reported(rootdir):
    spec_store(rootdir)["vendor"] = {
        "id": "vendor",
        "title": "V",
        "keywords": ["x"],
        "sources": [{"kind": "page", "id": "p", "url": URL}],
    }
    web, kept = Page(V1), []
    for hour, body in enumerate([V1, V2, V1, V2], start=9):
        web.body = body
        kept.append(
            tick(rootdir=rootdir, http_get=web, now=T0.replace(hour=hour), force=True)[
                "items_kept"
            ]
        )
    assert kept == [1, 1, 1, 1]  # keep_all is the page kind's default


def test_a_long_page_is_compared_only_where_its_old_lines_were_kept():
    old = [f"line {i}" for i in range(MAX_STATE_LINES + 3000)]
    new = list(old)
    new[10], new[MAX_STATE_LINES + 100] = "line ten, edited", "far edit"
    source = {"kind": "page", "url": URL}
    _, state = fetch_page(source, state={}, http_get=Page(_html(old)))
    assert state["truncated"] and len(state["lines"]) == MAX_STATE_LINES
    (item,), _ = fetch_page(source, state=state, http_get=Page(_html(new)))
    assert item["summary"] == "Changed: line 10 → line ten, edited"
    far = list(old)
    far[MAX_STATE_LINES + 100] = "far edit"
    (item,), _ = fetch_page(source, state=state, http_get=Page(_html(far)))
    assert item["summary"] == f"Changed beyond line {MAX_STATE_LINES} (not described)."


def test_an_empty_page_is_a_source_failure_not_a_version():
    with pytest.raises(RuntimeError, match="no readable text"):
        fetch_page(
            {"kind": "page", "url": URL},
            state={},
            http_get=Page(b"<html><script>render()</script></html>"),
        )


def test_changing_ignore_starts_a_new_baseline_silently():
    _, state = fetch_page(SOURCE, state={}, http_get=Page(V1))
    loose = {**SOURCE, "ignore": []}
    items, state = fetch_page(loose, state=state, http_get=Page(V1_RELOAD))
    assert items == [] and state["filters"] != ""
    items, _ = fetch_page(
        loose,
        state=state,
        http_get=Page(V1_RELOAD.replace(b"2026-01-08", b"2026-01-09")),
    )
    assert items and "Updated 2026-01-09" in items[0]["summary"]


def test_ignore_is_checked_when_the_source_is_added():
    with pytest.raises(SpecError, match="not a regular expression"):
        normalize_source({"kind": "page", "url": URL, "ignore": "("})
    with pytest.raises(SpecError, match="page sources only"):
        normalize_source({"kind": "feed", "url": URL, "ignore": "x"})
    assert normalize_source({"kind": "page", "url": URL})["keep_all"] is True
    assert normalize_source({"kind": "feed", "url": URL})["keep_all"] is False


def test_a_large_change_falls_back_to_set_differences_quickly():
    import time

    old = [f"row {i % 7}" for i in range(5000)]
    new = old[:2500] + ["inserted"] + old[2500:]
    start = time.perf_counter()
    d = describe_change(old, new + [f"tail {i}" for i in range(2500)])
    assert time.perf_counter() - start < 2 and "inserted" in d["added"]
