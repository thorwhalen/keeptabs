# keeptabs.pages

Watching a plain web page that has no feed: a pricing page, a changelog, a docs page.

The `page` source kind fetches one URL, reduces it to its readable lines, and keeps an
item each time those lines change: the first capture, then one item per new version,
whose summary says which lines changed (old → new), were added or were removed. A page
that goes back to an earlier version is a change like any other. Its state keeps the
validators of the last reply, a version counter, the hash of the last version and its
first lines, so a change is told from a reload.

A page is noisier than a feed: a date, a counter or a token in it changes at every
load. `ignore` (a regular expression, or a list of them in the YAML; on the command
line one expression, joined with `|`) drops the lines it matches before anything is
compared:

```default
{"kind": "page", "url": "https://example.org/pricing", "ignore": ["^Updated ", "\\d+ users online"]}
```

Changing `ignore` starts a new baseline silently: the next fetch records the page as
it now reads, and reports nothing for it.

A page whose readable text is empty (one rendered by script in the browser) is a
failure of the source, not a version: this kind reads HTML as served.

Everything a page returns was written by other people: it is data, and it is escaped
again where it is rendered ([`keeptabs.digest`](keeptabs.digest.html.md#module-keeptabs.digest)).

### Module Attributes

| [`MAX_SUMMARY_CHARS`](#keeptabs.pages.MAX_SUMMARY_CHARS)   | what a page item's summary may hold, in characters                                    |
|----------------------------------------------------------------------|---------------------------------------------------------------------------------------|
| [`MAX_STATE_LINES`](#keeptabs.pages.MAX_STATE_LINES)     | the lines of the last version kept in the source's state, to describe the next change |
| [`MAX_DIFF_LINES`](#keeptabs.pages.MAX_DIFF_LINES)      | above this many differing lines, a change is described by set differences, not a diff |

### Functions

| [`compile_ignore`](#keeptabs.pages.compile_ignore)(ignore)                           | The `ignore` patterns, compiled; a pattern that is not a valid regular expression raises `ValueError` naming it.                                                         |
|---------------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| [`decode_page`](#keeptabs.pages.decode_page)(body[, headers])                     | A page's text: the charset of the `content-type` header, else of a `<meta charset>`, else UTF-8; undecodable bytes are replaced.                                         |
| [`describe_change`](#keeptabs.pages.describe_change)(old_lines, new_lines, \*[, ...]) | What changed between two versions of a page: lines changed in place (old, new), lines added and lines removed, and a summary with the changes first, cut to `max_chars`. |
| [`fetch_page`](#keeptabs.pages.fetch_page)(source, \*, state, http_get)          | One web page at `source['url']`: an item for its first capture, then one per change of its readable lines (`source['ignore']` drops noisy lines first).                  |
| [`lines_hash`](#keeptabs.pages.lines_hash)(lines)                                | A short, stable fingerprint of a version of a page.                                                                                                                      |
| [`page_lines`](#keeptabs.pages.page_lines)(html, \*[, ignore])                   | The readable lines of a page, as a browser would break them, without the lines that match one of the `ignore` patterns.                                                  |
| [`page_title`](#keeptabs.pages.page_title)(html[, default])                      | The text of a page's `<title>`, or `default`.                                                                                                                            |

### keeptabs.pages.MAX_DIFF_LINES *= 2000*

above this many differing lines, a change is described by set differences, not a diff

### keeptabs.pages.MAX_STATE_LINES *= 5000*

the lines of the last version kept in the source’s state, to describe the next change

### keeptabs.pages.MAX_SUMMARY_CHARS *= 2000*

what a page item’s summary may hold, in characters

### keeptabs.pages.compile_ignore(ignore)

The `ignore` patterns, compiled; a pattern that is not a valid regular
expression raises `ValueError` naming it.

```pycon
>>> [p.pattern for p in compile_ignore('^Updated')]
['^Updated']
>>> compile_ignore(['('])
Traceback (most recent call last):
...
ValueError: ignore: '(' is not a regular expression (missing ), unterminated subpattern at position 0)
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)

### keeptabs.pages.decode_page(body, headers=None)

A page’s text: the charset of the `content-type` header, else of a
`<meta charset>`, else UTF-8; undecodable bytes are replaced.

```pycon
>>> decode_page('Café 5€'.encode('cp1252'), {'content-type': 'text/html; charset=windows-1252'})
'Café 5€'
>>> decode_page(b'<meta charset="iso-8859-1"><p>caf\xe9</p>')
'<meta charset="iso-8859-1"><p>café</p>'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### keeptabs.pages.describe_change(old_lines, new_lines, `*`, max_chars=2000)

What changed between two versions of a page: lines changed in place (old, new),
lines added and lines removed, and a summary with the changes first, cut to
`max_chars`.

```pycon
>>> d = describe_change(['Pro: 10 $', 'Team: 20 $'], ['Pro: 12 $', 'Team: 20 $'])
>>> d['changed'], d['added'], d['removed']
([('Pro: 10 $', 'Pro: 12 $')], [], [])
>>> d['summary']
'Changed: Pro: 10 $ → Pro: 12 $'
>>> describe_change(['a'], ['a', 'b', 'c'])['summary']
'Added: b / c'
```

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### keeptabs.pages.fetch_page(source, `*`, state, http_get)

One web page at `source['url']`: an item for its first capture, then one per
change of its readable lines (`source['ignore']` drops noisy lines first).

The item’s `key` names the change (`page:<canonical url>#<n>@<hash>`, `n`
counting the versions seen), so a return to an earlier version is a new item,
and a reload of the same version adds nothing.

### keeptabs.pages.lines_hash(lines)

A short, stable fingerprint of a version of a page.

```pycon
>>> lines_hash(['a', 'b']) == lines_hash(['a', 'b']) != lines_hash(['a', 'c'])
True
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### keeptabs.pages.page_lines(html, `*`, ignore=())

The readable lines of a page, as a browser would break them, without the
lines that match one of the `ignore` patterns.

Scripts, styles, the head and comments are dropped first; entities are decoded
after the tags are removed, so an escaped tag stays text.

```pycon
>>> page_lines('<head><title>T</title></head><h1>Plans</h1><p>Pro: 10&nbsp;$</p><script>x=1</script>')
['Plans', 'Pro: 10 $']
>>> page_lines('<p>Updated today</p><p>Pro: 10 $</p>', ignore=['^Updated'])
['Pro: 10 $']
>>> page_lines('<p>a &lt;b&gt; c</p>')
['a <b> c']
>>> page_lines('<p title="a>b" data-x=\'{"n": "c>1"}\'>x</p>')
['x']
```

* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)

### keeptabs.pages.page_title(html, default='')

The text of a page’s `<title>`, or `default`.

```pycon
>>> page_title('<html><head><title> Pricing &amp; plans </title></head></html>')
'Pricing & plans'
>>> page_title('<p>no title</p>', 'https://example.org')
'https://example.org'
```

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
