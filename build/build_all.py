#!/usr/bin/env python3
"""From brands.jsonl.gz to one catalogue and one stores file per country, plus the exact counts."""
import argparse
import collections
import json
import multiprocessing
import re
import sys
import tempfile
import time
from pathlib import Path

import catalog
import countries
import curated
import extract
import sources
import stores

_shared = {}


def split_by_country(brand_files, borders, folder, only=None):
    """Write one file per country and return the number of shops in each. Extracts may overlap, so skip repeats."""
    seen, date, rows = set(), "", collections.defaultdict(list)
    counts = collections.Counter()

    def shops():
        nonlocal date
        for path in brand_files:
            lines = extract.read_lines(path)
            date = max(date, next(lines)["date"])
            for s in lines:
                if (s["t"], s["id"]) not in seen:
                    seen.add((s["t"], s["id"]))
                    yield s

    def flush(code):
        with open(folder / f"{code}.jsonl", "a", encoding="utf-8") as f:
            f.writelines(json.dumps(s, ensure_ascii=False) + "\n" for s in rows.pop(code))

    for code, s in countries.with_country(shops(), borders):
        counts[code] += 1
        if code and (not only or code in only):
            rows[code].append(s)
            if len(rows[code]) >= 20_000:
                flush(code)
    for code in list(rows):
        flush(code)
    return date, counts


def start_worker(nsi, borders):
    _shared["brands"] = catalog.Brands(nsi)
    _shared["regions"] = countries.region_codes(borders)


def build_country(job):
    code, folder, out, counts_out, date, overrides = job
    path = folder / f"{code}.jsonl"
    shops = []
    if path.exists():
        with open(path, encoding="utf-8") as f:
            shops = [json.loads(line) for line in f]
    regions = _shared["regions"].get(code, {code.lower(), "001"})
    built, per_chain, notes = catalog.build(code, shops, _shared["brands"], regions, overrides)
    # The base catalogue covers a country without chains and without a file of its own.
    if not per_chain and not (overrides / f"{code.lower()}.json").exists():
        return code, 0, 0, 0, notes
    (out / f"catalog-{code.lower()}.json").write_bytes(catalog.dump(built))
    size = 0
    if per_chain:
        data = stores.encode(date, per_chain)
        size = len(data)
        (out / f"stores-{code.lower()}.bin").write_bytes(data)
    counts = {key: len(found) for key, found in sorted(per_chain.items())}
    (counts_out / f"{code.lower()}.json").write_text(json.dumps(counts, indent=1) + "\n")
    return code, len(counts), sum(counts.values()), size, notes


def write_base(path, count_folders, overrides=curated.OVERRIDES):
    """base-catalog.json. Later folders with counts win, so a small run falls back on the last full one."""
    counts = {p.stem.upper(): json.loads(p.read_text()) for folder in count_folders for p in folder.glob("??.json")}
    base, unknown = catalog.base_catalog(counts, overrides)
    path.write_bytes(catalog.dump(base))
    print(f"base-catalog.json: countries come from the counts of {len(counts)} countries", file=sys.stderr)
    if unknown:
        print(f"  no shops known, so offered everywhere: {', '.join(unknown)}", file=sys.stderr)


def build(brand_files, out, counts_out, only=None, cache=sources.FOLDER, overrides=curated.OVERRIDES, processes=4,
          last_counts=curated.ROOT / "counts"):
    """Fill the folders `out` and `counts_out`, which have to be empty."""
    nsi, borders = sources.fetch(cache)
    for folder in (out, counts_out):
        folder.mkdir(parents=True, exist_ok=True)
        if any(folder.iterdir()):
            raise SystemExit(f"{folder} is not empty")
    started = time.time()
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        date, counts = split_by_country(brand_files, countries.Borders(borders), work, only)
        print(f"{sum(counts.values())} shops, {counts[None]} outside all countries, {time.time() - started:.0f} s")
        codes = set(only or [c for c in counts if c])
        if not only:
            codes |= {p.stem.upper() for p in overrides.glob("??.json")}
        jobs = [(c, work, out, counts_out, date, overrides) for c in sorted(codes, key=lambda c: (-counts[c], c))]
        with multiprocessing.Pool(processes, start_worker, (nsi, borders)) as pool:
            results = list(pool.imap(build_country, jobs))
    write_base(out / "base-catalog.json", [last_counts, counts_out], overrides)
    for code, chains, shops, size, notes in results:
        if chains:
            print(f"{code} {chains:5d} chains {shops:7d} stores {size:8d} bytes")
        for note in notes:
            print(f"  note {note}")
    print(f"{sum(1 for r in results if r[1])} countries, {sum(r[1] for r in results)} chains, "
          f"{sum(r[2] for r in results)} stores, {sum(r[3] for r in results)} bytes, {time.time() - started:.0f} s")


def country_list(text):
    """"DE, at" -> ["AT", "DE"]. Empty text means all countries."""
    codes = sorted({c.strip().upper() for c in text.split(",") if c.strip()})
    if not all(re.fullmatch("[A-Z]{2}", c) for c in codes):
        raise argparse.ArgumentTypeError("expected country codes like DE,AT")
    return codes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("brands", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--counts", type=Path, required=True)
    parser.add_argument("--countries", type=country_list, default=[], help="only these, like DE,AT")
    args = parser.parse_args()
    build(args.brands, args.out, args.counts, args.countries)


if __name__ == "__main__":
    main()
