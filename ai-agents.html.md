# For AI agents

`keeptabs` ships artifacts for coding agents alongside its code. This page lists
them, says where each lives in the repository, and points at the
machine-readable copies of this documentation.

## Skills

Skills are folders holding a `SKILL.md` (the [Agent Skills](https://agentskills.io) format): a description that tells an agent when to use it and a body with the procedure. Install one into your agent with `gh skill` (any host: `--agent claude-code`, `copilot`, `cursor`, `codex`, `gemini`), or use the copy bundled in the wheel.

### `keeptabs-ask`

Answer questions from what a technology watch has collected, using the keeptabs command and its stores. Use when the user asks “what’s new in ”, “anything new on ”, “what happened this week in”, “catch me up on”, “what do we know about <model/library/company>”, “when was X released”, “is my watch working”, or asks for a digest or newsletter of a tracked subject.

```bash
gh skill install thorwhalen/keeptabs keeptabs-ask --agent claude-code
```

Source: [`keeptabs/data/skills/keeptabs-ask`](https://github.com/thorwhalen/keeptabs/tree/HEAD/keeptabs/data/skills/keeptabs-ask) (bundled with the pip package).

### `keeptabs-spec`

Create, refine and maintain a technology-watch specification with the keeptabs command. Use when the user wants to follow, track, monitor or stay up to date on a subject, technology, field or competitor; says “keep tabs on”, “veille”, “tech watch”, “technology watch”, “horizon scanning”, “keep me posted on”, “track this topic”, “add this newsletter/feed/repo to my watch”; or wants to change what a watch covers, how often it runs, or where its digests go.

```bash
gh skill install thorwhalen/keeptabs keeptabs-spec --agent claude-code
```

Source: [`keeptabs/data/skills/keeptabs-spec`](https://github.com/thorwhalen/keeptabs/tree/HEAD/keeptabs/data/skills/keeptabs-spec) (bundled with the pip package).

### `keeptabs-dev-architecture`

The architecture of the keeptabs package, for the agent developing it - the five seams and their defaults, the module map, the one-command test, what is deliberately not built, and the research synthesis and prior art behind the design. Use before changing the shape of keeptabs, adding a module, adding a surface (MCP, HTTP), adding a dependency, or when asking “why is it built this way” or “what did the research recommend”.

```bash
gh skill install thorwhalen/keeptabs keeptabs-dev-architecture --agent claude-code
```

Source: [`skills/keeptabs-dev-architecture`](https://github.com/thorwhalen/keeptabs/tree/HEAD/skills/keeptabs-dev-architecture).

### `keeptabs-dev-matching`

How relevance scoring, deduplication and entity matching work in the keeptabs package, and the researched ways to strengthen them - URL canonicalisation, near-duplicate detection, embeddings, entity resolution, novelty scoring, story clustering. Use when a watch is too noisy or misses items, when the same story is stored twice, when changing keyword_matcher or canonical_url, or when adding an embedding or model-based matcher.

```bash
gh skill install thorwhalen/keeptabs keeptabs-dev-matching --agent claude-code
```

Source: [`skills/keeptabs-dev-matching`](https://github.com/thorwhalen/keeptabs/tree/HEAD/skills/keeptabs-dev-matching).

### `keeptabs-dev-scheduling-digests`

How the scheduled run and the digests work in the keeptabs package, and the researched options behind them - due-ness from stored state, backoff, locking, launchd, cron and systemd, digest structure, model-written summaries with grounded citations, and delivery by email, Slack and GitHub Discussions. Use when changing tick, cadence or backoff, adding a scheduler installer, adding a delivery channel, adding a model-based summarizer, or debugging a digest that did not arrive.

```bash
gh skill install thorwhalen/keeptabs keeptabs-dev-scheduling-digests --agent claude-code
```

Source: [`skills/keeptabs-dev-scheduling-digests`](https://github.com/thorwhalen/keeptabs/tree/HEAD/skills/keeptabs-dev-scheduling-digests).

### `keeptabs-dev-sources`

How to add or change a source kind in the keeptabs package - the fetcher contract, conditional requests, cursors, the offline test fixture, and the researched options for feeds, full-text extraction, newsletters by email, research and code APIs, and web search. Use when adding a fetcher (Hugging Face, Reddit, OpenAlex, a search API, a browser), changing how newsletters are read, debugging a source that fails or returns nothing, or choosing a library for ingestion.

```bash
gh skill install thorwhalen/keeptabs keeptabs-dev-sources --agent claude-code
```

Source: [`skills/keeptabs-dev-sources`](https://github.com/thorwhalen/keeptabs/tree/HEAD/skills/keeptabs-dev-sources).

The bundled skills are also on disk after `pip install keeptabs`, under the package’s `data/skills/` directory; link them into an agent without network access with `skill link-skills <that directory>`.

## Instruction files

Files agents read before working in this repository.

- [`.claude/CLAUDE.md`](https://github.com/thorwhalen/keeptabs/tree/HEAD/.claude/CLAUDE.md): read by Claude Code

## Machine-readable documentation

This site publishes the same documentation in forms that fit an agent’s context window:

- [`llms.txt`](https://thorwhalen.github.io/keeptabs/llms.txt): an index of every page with a one-line description ([llms.txt](https://llmstxt.org) format)
- [`keeptabs.md`](https://thorwhalen.github.io/keeptabs/keeptabs.md): the whole documentation as one Markdown file
- `<page>.html.md`: a rendered Markdown twin of every page, advertised from each page’s `<head>` with `<link rel="alternate" type="text/markdown">`
- [`objects.inv`](https://thorwhalen.github.io/keeptabs/objects.inv): the Sphinx inventory: a symbol-to-URL index (`sphobjinv convert plain objects.inv -`)
