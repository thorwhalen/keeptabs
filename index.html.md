# keeptabs

Keep tabs on the subjects you care about: say what to follow, let a scheduled run collect what is new, and ask what changed.

```default
pip install keeptabs
```

This is technology watch, also called horizon scanning, and *veille* in French. It is built to be driven by an AI agent: the agent writes the specification with you, the package does the collecting, and an agent answers your questions from what was collected.

## Quick start

```bash
keeptabs init-watch "Generative AI" --example gen-ai --watch-id gen-ai
keeptabs tick
keeptabs whats-new gen-ai --as-text
```

The first command creates a watch from a shipped example. The second fetches every source that is due, keeps what matches, and stores it. The third prints what is new, grouped by subtopic, with links.

In Python, by watch id:

```python
from keeptabs import tools

tools.tick()
news = tools.whats_new("gen-ai", since="3d")
```

Or with the stores in hand:

```python
from keeptabs import watch_mall

mall = watch_mall("gen-ai")  # stores: items, dropped, entities, runs, digests, state
recent = [item for item in mall["items"].values() if item["score"] >= 3]
```

## How it works

A **watch** is one subject you follow. Its specification is a YAML file that starts as a vague idea and gets sharper over time: a scope, subtopics with keywords, named things to track (models, libraries, companies), sources, and how often to report.

A **tick** is one run. It works out which sources are due from their stored state, fetches them, drops what it has already seen, scores each item against the specification, and stores what is relevant. It is safe to run as often as you like, so any scheduler can trigger it.

A **digest** is the answer to “what’s new”: the items acquired since the last one, grouped by subtopic. It is stored locally, and sent to the channels you chose only if you turned that on.

Everything is stored under `~/.local/share/keeptabs/`, in stores with a dictionary interface:

```default
specs/<watch id>.yaml
data/<watch id>/{items,dropped,entities,runs,digests,state}/<key>.json
```

Set `KEEPTABS_ROOTDIR`, or pass `rootdir=`, to put it elsewhere.

## Building a watch

```bash
keeptabs init-watch "Music AI" --intent "real-time music generation and gesture control"
keeptabs add-keywords music-ai "real-time music generation, neural audio synthesis" --subtopic "Real-time generation" --priority high
keeptabs add-entity music-ai "Magenta RealTime" --kind model --aliases "Magenta RT"
keeptabs add-source music-ai arxiv 'cat:cs.SD AND all:"real-time"' --cadence 1d
keeptabs add-source music-ai github_releases magenta/magenta-realtime --keep-all
keeptabs add-source music-ai feed https://example.org/blog/feed.xml --cadence 12h
keeptabs tick --watch music-ai --force
```

| Source kind       | Target                                                                                                                                       | Notes                                                                                                                                                                                                                                                                 |
|-------------------|----------------------------------------------------------------------------------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| `feed`            | feed URL                                                                                                                                     | RSS or Atom, fetched conditionally                                                                                                                                                                                                                                    |
| `arxiv`           | arXiv query                                                                                                                                  | newest first                                                                                                                                                                                                                                                          |
| `github_releases` | `owner/name`                                                                                                                                 | releases of a repository                                                                                                                                                                                                                                              |
| `hackernews`      | search words                                                                                                                                 |                                                                                                                                                                                                                                                                       |
| `news_search`     | search words                                                                                                                                 | news articles                                                                                                                                                                                                                                                         |
| `email`           | sender address                                                                                                                               | newsletters in a mailbox, read through [correspond](https://github.com/thorwhalen/correspond); needs `pip install 'keeptabs[mail]'`                                                                                                                                   |
| `openalex`        | an [OpenAlex filter](https://docs.openalex.org/how-to-use-the-api/get-lists-of-entities/filter-entity-lists), e.g. `primary_topic.id:T11309` | newest works; optional `OPENALEX_API_KEY` and `OPENALEX_MAILTO`                                                                                                                                                                                                       |
| `crossref`        | a [Crossref filter](https://api.crossref.org/swagger-ui/index.html), e.g. `container-title:Computer Music Journal`                           | newest by creation date; optional `CROSSREF_MAILTO` (polite pool)                                                                                                                                                                                                     |
| `pubmed`          | a PubMed query, e.g. `"music therapy"[Title/Abstract]`                                                                                       | records by entry date (DOI url when known); no abstract; optional `NCBI_API_KEY`; combine MeSH terms with free text                                                                                                                                                   |
| `europepmc`       | a Europe PMC query                                                                                                                           | newest by first index date; preprints and open-access status; no key                                                                                                                                                                                                  |
| `page`            | a web page URL                                                                                                                               | a page with no feed (pricing, changelog, docs): one item at the first capture, then one per change of its readable text (old → new, added, removed); keeps all its items by default; `ignore` (a regular expression, or a list) drops lines that change at every load |
| `epo_ops`         | an [EPO Open Patent Services](https://developers.epo.org) CQL query, e.g. `ta=(music and synthesis)`                                         | patent documents by publication date (the first fetch looks back 30 days; OPS cannot sort); needs `EPO_OPS_KEY` and `EPO_OPS_SECRET` (a free registration; yours to do)                                                                                               |

A `feed` whose entries link to places on one page (a changelog’s `page#v1`, `page#v2`) gives one item per entry; any other page is one item, whatever fragment its links have. A reply that is not a feed (a site that moved and answers with a web page) is a failure, shown by `keeptabs due`. The `email` kind looks three days back at each run, so mail that arrives late, or after a message with a wrong date, is still read.

The scholarly kinds keep a date cursor (the day of the last fetch, with a day of overlap, so a late arrival is still seen), take their keys and contact addresses from the environment only, and the first fetch takes at most `max_items`; a later one takes what is new, up to 1000. `openalex` is the exception to the day of overlap: it asks a fortnight back by publication date (works are often indexed late), and works already delivered do not count against the 1000. Each fetch therefore pages through the whole fortnight again (up to 200 works a request), so keep the filter narrow. Beyond 1000 new works a fetch, the rest wait for the next one and are lost once they leave the fortnight. A work indexed more than 14 days after its publication date may not be seen (OpenAlex’s filter for that needs a paid plan). `epo_ops` is the one kind that needs credentials (an OAuth token call; the key and secret go to the token endpoint only). A fetcher of your own can send request headers or a POST body through `http_get(url, headers=..., data=...)`; pass them only when needed, so an `http_get` that predates them keeps working for the other kinds.

Some things only you can do, such as subscribing to a newsletter or providing a key. An agent records them with `keeptabs add-action`, the sources that depend on them are skipped until `keeptabs resolve-action`, and `keeptabs pending` lists what is waiting on you.

### Watching a page that has no feed

A competitor’s pricing page, a changelog kept as a web page, a docs page: the `page` kind keeps one item per change of the page’s readable text (scripts, styles and the head are left out), so a reload of the same text adds nothing, a change becomes an item whose summary gives the lines changed (old → new), added and removed, and a return to an earlier version is reported too.

```bash
keeptabs add-source vendor page https://vendor.example.org/pricing --cadence 1d --ignore '^Last updated|\d+ users online'
```

Pass `--ignore` (one regular expression, several joined with `|`; a list in the YAML) for a line that changes at every load, or every tick will report a change; changing it later starts a new baseline without reporting one. A page kind keeps all its items without a keyword match, since a change rarely repeats the watch’s keywords. It reads HTML as served: a page whose text is rendered by script in the browser is reported as a failing source. A watched page should be public: a page behind a login is not what this kind is for.

## Asking

```bash
keeptabs whats-new music-ai --since 3d --as-text
keeptabs items music-ai --query "latency" --entity magenta-realtime
keeptabs entities music-ai
keeptabs due          # what runs next, what is failing
```

Add `--json` to any command for the full result.

## Looking up a patent by number

A watch follows what is newly published; `patent-status` answers what happened to a patent you already know: its INPADOC family and the legal events the offices reported (grant, lapse, fees, opposition), from EPO Open Patent Services, one call per number. It needs the same `EPO_OPS_KEY` and `EPO_OPS_SECRET` as the `epo_ops` source.

```bash
keeptabs patent-status EP1000000B1            # legal events, oldest first
keeptabs patent-status EP1000000 US9741327 --family-only
```

In Python, `keeptabs.patents.legal_status(number)` and `keeptabs.patents.family(number)` return plain dicts; both take `http_get=` and `env=` like the fetchers. The events are the offices’ own reports: they do not say by themselves where a patent is in force, and some (US maintenance fees) are often missing. Each event carries the reporting `office`, the `state` it concerns and its `effective` date when the office gives them; that field mapping follows the INPADOC field list and has not yet been checked against a recorded OPS reply. Numbers are sent as written: a form OPS writes differently (a US pre-grant publication’s year, an old two-digit WO year) may be reported as unknown, or come back with `matched: false` when the family is found but no member carries that number and kind.

## Scheduling

```bash
keeptabs schedule                 # a launchd entry on macOS, a cron line elsewhere
keeptabs schedule --kind systemd
```

It prints the entry and how to install it. It installs nothing.

## Digests

In the specification:

```yaml
digest:
  cadence: 1w
  channels:
    - email:someone@example.org
    - github:owner/repo#12      # a discussion
    - slack:                    # webhook URL in KEEPTABS_SLACK_WEBHOOK_URL
    - slack:team                # webhook URL in KEEPTABS_SLACK_WEBHOOK_URL_TEAM
  auto_send: false
```

`keeptabs digest <watch>` is a dry run: it shows the digest and what would be sent where, and changes nothing. `keeptabs digest <watch> --send` sends that same digest, and from then on its items count as reported. The scheduled run writes the digest to the local store, and sends it only when `auto_send` is true. With channels and no `auto_send`, the items wait for your `--send`. Items count as reported only once every channel took the digest, so one that did not arrive is sent again. Email and GitHub go through `correspond`, so they pass its outbound checks.

What the items say was written by other people. Titles and summaries are escaped in a digest, and every link is built from a stored item’s URL.

## Agent skills

Two skills ship with the package, in `keeptabs/data/skills/`:

- `keeptabs-spec`: create and refine a watch with the user.
- `keeptabs-ask`: answer questions from what a watch collected.

## Extending

Each part that you may want to replace is one keyword argument of `tick` or `make_digest`, with a default that works out of the box.

| Argument                    | Default                             | Replace it to                                            |
|-----------------------------|-------------------------------------|----------------------------------------------------------|
| `rootdir=`                  | `~/.local/share/keeptabs`           | keep the local files elsewhere                           |
| `specs=`, `malls=`, `lock=` | local files, a local file lock      | store elsewhere, with any `MutableMapping`               |
| `fetchers=`, `http_get=`    | standard library HTTP, `feedparser` | add a source kind, or use another HTTP client            |
| `matcher=`                  | whole-word keyword scoring          | score with embeddings or a model, detect near-duplicates |
| `summarizer=`               | Markdown, no model                  | write the digest with a model                            |
| `senders=`                  | `correspond`, a Slack webhook       | add a delivery channel                                   |

A source kind is any name that has a fetcher at run time. A kind of your own says what to fetch in its `target` field:

```python
from keeptabs import tick


def fetch_my_api(source, *, state, http_get):
    reply = http_get(f"https://api.example.org/new?q={source['target']}")
    ...
    return items, state  # items: dicts with at least 'url' and 'title'


tick(fetchers={"my_api": fetch_my_api})  # for sources with kind: my_api
```

A matcher receives the watch’s stores, so it can compare an item with what is already there:

```python
def matcher(item, spec, *, mall):
    ...
    return {
        "score": 3.0,
        "subtopics": [],
        "entities": [],
        "matched": [],
        "duplicate_of": None,
    }
```

To keep everything in stores of your own, give both, and the run takes no local lock:

```python
tick(specs=my_specs, malls=lambda watch_id: my_stores_for(watch_id))
```

The command line and the shipped skills run with what `keeptabs.tools.components` returns, which is the one place to change for another surface.

## What it does not do yet

- It does not discover new things to track by itself: an agent adds them with `add-entity`. A matcher of your own may name new things, which are stored as candidates.
- It matches by keywords. Near-duplicates under different URLs are stored separately.
- An item judged irrelevant is not judged again when the keywords change later. It is kept in the `dropped` store, with its score.
- Newsletter reading keeps one item per message, filtered by sender.
