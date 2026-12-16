# About this build

This documentation was built on **2026-12-16 11:44 UTC** from commit a5d50c2 on branch main, for **keeptabs 0.0.8** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | a5d50c27f3dfe7b72321fb30569440d3410af7ca |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/thorwhalen/keeptabs   |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | thorwhalen/keeptabs                                                           |
| Run          | 49788493576                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | a5d50c27f3dfe7b72321fb30569440d3410af7ca (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.26  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                                         |
|---------------|-----------------------------------------|
| theme         | auto (Sphinx theme pydata_sphinx_theme) |
| accent        | #665900                                 |
| api_generator | autosummary                             |
| ignore        | tests/, scrap/, examples/               |
| agent_outputs | true                                    |
| aggregates    | md                                      |
| ai_artifacts  | true                                    |

## Package on PyPI

Latest release: 0.0.8, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/thorwhalen/keeptabs && cd keeptabs
git checkout a5d50c27f3dfe7b72321fb30569440d3410af7ca
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
