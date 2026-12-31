#!/usr/bin/env python3
"""Write index.json. A file gets a new version only if its content changed, otherwise the old bytes stay."""
import argparse
import datetime
import hashlib
import json
import re
import zlib
from pathlib import Path

import stores


def content(path):
    data = path.read_bytes()
    return stores.content(data) if path.suffix == ".bin" else data


def next_version(day, old=0):
    """yyyymmddNN, always greater than the old one."""
    return max(int(day.strftime("%Y%m%d")) * 100 + 1, old + 1)


def same_content(path, previous, old):
    """True if the previous release has this file with the same content. Its files are checked against its index."""
    before = previous / path.name
    if not old:
        return False
    if hashlib.sha256(before.read_bytes()).hexdigest() != old["sha256"]:
        raise SystemExit(f"{before} does not match the previous index.json")
    return content(path) == content(before)


def describe(path, previous, old, day, address):
    if same_content(path, previous, old):
        path.write_bytes((previous / path.name).read_bytes())
        version = old["version"]
    else:
        version = next_version(day, old["version"] if old else 0)
    data = path.read_bytes()
    result = {"version": version, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
              "url": f"{address}/{path.name}"}
    if path.suffix == ".bin":
        date, _, _, count = stores.HEADER.unpack_from(zlib.decompress(data, -15))[3:]
        text = str(date)
        result |= {"dataDate": f"{text[:4]}-{text[4:6]}-{text[6:]}", "count": count}
    return result


def build_index(dist, previous, address, day):
    path = previous / "index.json"
    old = json.loads(path.read_text())["countries"] if path.exists() else {}
    result = {}
    for file in sorted(dist.glob("catalog-??.json")):
        code = file.stem[-2:]
        before = old.get(code.upper(), {})
        entry = {"catalog": describe(file, previous, before.get("catalog"), day, address)}
        shops = dist / f"stores-{code}.bin"
        if shops.exists():
            entry["stores"] = describe(shops, previous, before.get("stores"), day, address)
        result[code.upper()] = entry
    return {"format": 1, "movedTo": None, "countries": result}


def release_address(repository, tag):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repository) or not re.fullmatch(r"[\w.-]+", tag):
        raise SystemExit("unexpected name of the repository or the tag")
    return f"https://github.com/{repository}/releases/download/{tag}"


def write(dist, previous, address, day=None):
    day = day or datetime.datetime.now(datetime.timezone.utc).date()
    index = build_index(dist, previous, address, day)
    (dist / "index.json").write_text(json.dumps(index, indent=1) + "\n")
    return index


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, required=True)
    parser.add_argument("--previous", type=Path, required=True, help="files of the last release, may be empty")
    parser.add_argument("--repository", required=True)
    parser.add_argument("--tag", required=True)
    args = parser.parse_args()
    index = write(args.dist, args.previous, release_address(args.repository, args.tag))
    print(f"index of {len(index['countries'])} countries for {args.tag}")


if __name__ == "__main__":
    main()
