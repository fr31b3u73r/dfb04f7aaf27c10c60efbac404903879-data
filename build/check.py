#!/usr/bin/env python3
"""Compare a build with the last one. A country that lost too many shops keeps its previous files."""
import argparse
import json
import shutil
from pathlib import Path

import curated
from build_all import country_list

CHAIN_LOSS, COUNTRY_LOSS = 0.20, 0.10
# Losses below these numbers are normal mapping work, for example 3 -> 2 shops.
CHAIN_FLOOR, COUNTRY_FLOOR = 10, 20


def replaced_keys(old, country, overrides):
    """Keys that vanished on purpose: excluded by hand, or a Wikidata id that got a curated key."""
    merchants, excluded = curated.for_country(country, overrides)
    own = {w: curated.key_of(m) for m in merchants for w in m.get("wikidata", [])}
    renamed = curated.slugs(overrides) | own
    return {k for k in old if k in excluded or renamed.get(k, k) != k}


def problems(old, new, gone=()):
    """Reasons to distrust the new counts, empty if all is fine."""
    old = {k: n for k, n in old.items() if k not in gone}
    found = [f"{key} {n} -> {new.get(key, 0)}" for key, n in old.items()
             if n - new.get(key, 0) > n * CHAIN_LOSS and n - new.get(key, 0) >= CHAIN_FLOOR]
    before, after = sum(old.values()), sum(new.values())
    if before - after > before * COUNTRY_LOSS and before - after >= COUNTRY_FLOOR:
        found.insert(0, f"all {before} -> {after}")
    return found


def load(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def check(dist, new_counts, previous, counts, accept=(), only=(), overrides=curated.OVERRIDES):
    """Put previous files back into `dist` where needed and bring `counts` up to date. Returns messages."""
    messages = []
    index = load(previous / "index.json").get("countries", {})
    counted = {p.stem.upper() for p in counts.glob("??.json")}
    built = {p.stem.upper() for p in new_counts.glob("??.json")}
    for country in sorted(set(index) | counted | built):
        name = f"{country.lower()}.json"
        old = load(counts / name)
        if only and country not in only:
            reasons = ["not part of this run"]
        elif "ALL" in accept or country in accept:
            reasons = []
        else:
            reasons = problems(old, load(new_counts / name), replaced_keys(old, country, overrides))
            messages += [f"{country} keeps its previous files: {'; '.join(reasons)}"] if reasons else []
        if not reasons:
            if country in built:
                shutil.copyfile(new_counts / name, counts / name)
            else:
                (counts / name).unlink(missing_ok=True)
            continue
        files = [f"catalog-{country.lower()}.json", f"stores-{country.lower()}.bin"]
        if country not in index:
            if only and country not in only:
                continue
            raise SystemExit(f"{messages[-1]}\nbut the previous release has no files for it. "
                             f"Run again and accept {country} if the loss is real.")
        for file, part in zip(files, ("catalog", "stores")):
            (dist / file).unlink(missing_ok=True)
            if part in index[country]:
                shutil.copyfile(previous / file, dist / file)
    return messages


def accept_list(text):
    return ["ALL"] if text.strip().lower() == "all" else country_list(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, required=True)
    parser.add_argument("--new-counts", type=Path, required=True)
    parser.add_argument("--previous", type=Path, required=True, help="files of the last release, may be empty")
    parser.add_argument("--counts", type=Path, default=curated.ROOT / "counts")
    parser.add_argument("--accept", type=accept_list, default=[], help="countries whose losses are real, or all")
    parser.add_argument("--countries", type=country_list, default=[], help="the run was limited to these")
    args = parser.parse_args()
    args.counts.mkdir(exist_ok=True)
    messages = check(args.dist, args.new_counts, args.previous, args.counts, args.accept, args.countries)
    for text in messages:
        # GitHub shows lines of this form on the page of the run.
        print(f"::warning::{text}")
    print(f"{len(messages)} countries keep their previous files because of losses")


if __name__ == "__main__":
    main()
