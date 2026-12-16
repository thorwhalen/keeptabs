# keeptabs.ops

The EPO Open Patent Services (OPS 3.2) client that keeptabs’ patent parts share.

OPS needs a free registration (developers.epo.org): `EPO_OPS_KEY` and
`EPO_OPS_SECRET` from the environment (`env=`) buy an OAuth access token, and
only the token call ever sees them. Every request goes through an injected
`http_get` (the contract of [`keeptabs.fetchers`](keeptabs.fetchers.html.md#module-keeptabs.fetchers)), so tests pass a fake and no
network is touched.

Two users today: the `epo_ops` watch source ([`keeptabs.scholarly.fetch_epo_ops()`](keeptabs.scholarly.html.md#keeptabs.scholarly.fetch_epo_ops),
a search for what is new) and the lookup by number ([`keeptabs.patents`](keeptabs.patents.html.md#module-keeptabs.patents), legal
events and families). OPS’s JSON is a transcription of its XML: a one-element list
arrives as the element itself ([`aslist()`](#keeptabs.ops.aslist)), text sits under `$` and attributes
under `@`.

### Functions

| [`aslist`](#keeptabs.ops.aslist)(value)                              | OPS's JSON turns a one-element collection into the element itself.                                                                 |
|---------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------|
| [`ops_date`](#keeptabs.ops.ops_date)(compact)                          | `20261203` as `2026-12-03`.                                                                                                        |
| [`ops_json`](#keeptabs.ops.ops_json)(path, \*, http_get, env[, token]) | The JSON reply of `GET {OPS_REST_API}/{path}`, or `None` when OPS answers 404 (its way of saying "no such document" and "no hit"). |
| [`ops_pick`](#keeptabs.ops.ops_pick)(nodes[, lang])                    | The `lang` node of an OPS JSON collection, else its first, else `{}`.                                                              |
| [`ops_text`](#keeptabs.ops.ops_text)(node)                             | The `$` text of an OPS JSON node (or the first of several).                                                                        |
| [`ops_token`](#keeptabs.ops.ops_token)(http_get, env)                   | An OPS access token (OAuth client credentials), from `EPO_OPS_KEY` and `EPO_OPS_SECRET`.                                           |

### keeptabs.ops.aslist(value)

OPS’s JSON turns a one-element collection into the element itself.

### keeptabs.ops.ops_date(compact)

`20261203` as `2026-12-03`.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str) | [`None`](https://docs.python.org/3/builtins/constants.html#None)

### keeptabs.ops.ops_json(path, `*`, http_get, env, token=None)

The JSON reply of `GET {OPS_REST_API}/{path}`, or `None` when OPS answers
404 (its way of saying “no such document” and “no hit”). `token` reuses an
access token across calls; without one a token call is made first. Any other
refusal (quota, credentials, a malformed number) is an error naming the host.

### keeptabs.ops.ops_pick(nodes, lang='en')

The `lang` node of an OPS JSON collection, else its first, else `{}`.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)

### keeptabs.ops.ops_text(node)

The `$` text of an OPS JSON node (or the first of several).

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)

### keeptabs.ops.ops_token(http_get, env)

An OPS access token (OAuth client credentials), from `EPO_OPS_KEY` and
`EPO_OPS_SECRET`. Neither appears in an error message.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
