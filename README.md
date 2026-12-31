# Chain stores of the world, from OpenStreetMap

Which chains exist in a country, and where are their shops? This repository answers that with small files per country,
rebuilt every month. An app can load only the countries it needs.

Start here: `https://github.com/fr31b3u73r/dfb04f7aaf27c10c60efbac404903879-data/releases/latest/download/index.json`

The files are described in [FORMAT.md](FORMAT.md). Shops: © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright),
[ODbL 1.0](LICENSE-DATA). Code: [MIT](LICENSE). Other sources: [NOTICE](NOTICE).

The data is as complete as OpenStreetMap is in that country. It does not say whether a chain sells vouchers or whether a
shop accepts them.

## How a build works

The planet file (97 GB) is too big for the disk of a free GitHub runner (14 GB). It is sorted: first all nodes, then ways,
then relations. A relation names its ways and a way names its nodes, but only nodes have coordinates. So the build reads
it from back to front, and downloads every byte only once.

| Job | What it does |
|---|---|
| `prepare` | Find the newest planet, cut it into 8 parts with nodes, 4 with ways and 1 with relations. Read the relations |
| `scan` ×4 | Read the ways: shops, and ways that belong to a relation. Note the nodes they need |
| `locate` ×8 | Read the nodes: shops, and the coordinates of the noted nodes |
| `build` | Centres, country, type of shop, duplicates within 60 m, names, `overrides/`. Write the files |
| `check` | Compare with `counts/`. Decide on versions, write `index.json` |
| `release` | Fill a draft, read it back, compare, publish. Commit `counts/`, keep the last 3 releases |

A chain is listed from 3 shops in a country. Its name is the one used most often there.

## When a country keeps its old files

If a chain loses more than 20 % (and at least 10 shops) or a country more than 10 % (and at least 20), the country keeps
its previous files. The run shows a warning with the numbers. If the loss is real, start "Monthly build" by hand and enter
the country under `accept`. Until then it stays on the old version.

If a run fails, the last release simply stays online. Failed jobs can be repeated on their own for 3 days.

## Build a single country yourself

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python build/run_local.py --geofabrik europe/luxembourg --countries LU --out dist
.venv/bin/python build/run_local.py --pbf germany-latest.osm.pbf --countries DE --out dist-de
```

Germany takes about a minute after the download. Please use Geofabrik only for single small extracts.

## Correct or add chains

Edit `overrides/xx.json`, or `overrides/_base.json` for all countries. The fields are described in FORMAT.md. Then:

```sh
python3 build/validate.py                  # needs no packages
.venv/bin/python -m unittest discover -s tests
```

- A key is stored in the vouchers of the app. Never change or reuse one.
- One brand has the same key in all files. A key given in one country file is used in all other countries as well.
- The build prints a note if an entry has no shops in the data (often a wrong Wikidata id) or if a chain is listed twice.

## Update the sources

Version and checksum of the name-suggestion-index and the borders are in `build/sources.py`, Python packages in
`requirements.txt`, actions in `.github/workflows/`. All are pinned and change only by hand.
