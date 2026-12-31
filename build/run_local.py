#!/usr/bin/env python3
"""Build single countries on your own computer, with the same code as the monthly run.

    python3 build/run_local.py --pbf austria-latest.osm.pbf --countries AT --out dist
    python3 build/run_local.py --geofabrik europe/austria --countries AT --out dist

The countries have to lie completely inside the given extracts. For the whole world use the planet file, not Geofabrik.
"""
import argparse
import hashlib
import re
import shutil
import tempfile
import urllib.request
from pathlib import Path

import build_all
import extract
import index
import planet


def download(region, target):
    """One extract from Geofabrik, checked against its MD5 file."""
    if not re.fullmatch(r"[a-z0-9-]+(/[a-z0-9-]+)*", region):
        raise SystemExit("expected a region like europe/austria")
    address = f"https://download.geofabrik.de/{region}-latest.osm.pbf"
    digest = hashlib.md5()
    remote = planet.Remote(address)
    remote.etag = None  # The mirrors behind this address use different ones. The MD5 sum below covers it.
    with open(target, "wb") as f:
        for block in remote.stream(0, remote.size):
            digest.update(block)
            f.write(block)
    request = urllib.request.Request(address + ".md5", headers={"User-Agent": planet.USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as r:
        if r.read().decode().split()[0] != digest.hexdigest():
            raise SystemExit(f"{address} is damaged, try again")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pbf", type=Path, nargs="+", default=[], help="local extracts")
    parser.add_argument("--geofabrik", nargs="+", default=[], metavar="REGION", help="small extracts to download")
    parser.add_argument("--countries", type=build_all.country_list, required=True, help="like DE,AT")
    parser.add_argument("--out", type=Path, required=True, help="new folder for the files")
    parser.add_argument("--repository", default="local/local", help="owner/name for the addresses in index.json")
    parser.add_argument("--tag", default="local")
    args = parser.parse_args()
    if not args.pbf and not args.geofabrik:
        parser.error("give --pbf or --geofabrik")
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        for number, region in enumerate(args.geofabrik):
            download(region, work / f"{number}.osm.pbf")
        files = args.pbf + sorted(work.glob("*.osm.pbf"))
        brands = []
        for number, pbf in enumerate(files):
            steps = work / f"steps-{number}"
            steps.mkdir()
            brands.append(work / f"{number}.jsonl.gz")
            extract.extract_file(pbf, steps, brands[-1])
            shutil.rmtree(steps)
        build_all.build(brands, args.out, work / "counts", args.countries)
        (work / "previous").mkdir()
        index.write(args.out, work / "previous", index.release_address(args.repository, args.tag))


if __name__ == "__main__":
    main()
