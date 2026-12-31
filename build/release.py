#!/usr/bin/env python3
"""Everything that talks to GitHub releases, through the gh command line tool. Only for the workflow.

    previous FOLDER       download the files of the last release, or leave the folder empty on the first run
    next-tag              print an unused tag for today
    publish FOLDER TAG    fill a draft, download it again, compare, then make it the latest release
    clean                 delete all but the last releases made by this workflow
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

TAG = re.compile(r"data-\d{10}")
AUTHOR = "github-actions[bot]"
KEEP = 3
BATCH = 25
TRIES = 8


def gh(*args):
    result = subprocess.run(["gh", *map(str, args)], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"gh {' '.join(map(str, args[:3]))}: {result.stderr.strip()}")
    return result.stdout


def releases():
    """Releases of this workflow, newest first. Anything else in the repository is never touched."""
    pages = json.loads(gh("api", "--paginate", "--slurp",
                          f"repos/{os.environ['GITHUB_REPOSITORY']}/releases?per_page=100"))
    found = [r for page in pages for r in page if TAG.fullmatch(r["tag_name"]) and r["author"]["login"] == AUTHOR]
    return sorted(found, key=lambda r: r["tag_name"], reverse=True)


def published(all_releases):
    return [r for r in all_releases if not r["draft"]]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def download(tag, folder):
    folder.mkdir(parents=True, exist_ok=True)
    for attempt in range(TRIES):
        try:
            gh("release", "download", tag, "--dir", folder, "--clobber")
            return
        except RuntimeError as problem:
            if attempt == TRIES - 1:
                raise
            print(problem, flush=True)
            time.sleep(15 * 2 ** min(attempt, 4))


def previous(folder):
    last = published(releases())
    folder.mkdir(parents=True, exist_ok=True)
    if not last:
        print("no previous release")
        return
    download(last[0]["tag_name"], folder)
    index = json.loads((folder / "index.json").read_text())
    for country in index["countries"].values():
        for entry in country.values():
            if digest(folder / entry["url"].rsplit("/", 1)[1]) != entry["sha256"]:
                raise SystemExit(f"{entry['url']} does not match its checksum")
    print(f"previous release {last[0]['tag_name']}, {len(index['countries'])} countries")


def next_tag(tags, day):
    number = 1
    while f"data-{day:%Y%m%d}{number:02d}" in tags:
        number += 1
    return f"data-{day:%Y%m%d}{number:02d}"


def upload(tag, files):
    """In small batches. GitHub slows down many uploads in a row, so wait longer after each refusal."""
    waiting, failures = sorted(files), 0
    while waiting:
        try:
            gh("release", "upload", tag, *waiting[:BATCH], "--clobber")
            waiting, failures = waiting[BATCH:], 0
        except RuntimeError as problem:
            failures += 1
            if failures == TRIES:
                raise
            print(problem, flush=True)
            time.sleep(min(900, 30 * 2 ** failures))


def publish(folder, tag):
    if not TAG.fullmatch(tag):
        raise SystemExit(f"unexpected tag {tag}")
    files = [p for p in folder.iterdir() if p.is_file()]
    index = json.loads((folder / "index.json").read_text())
    stores = sum(c.get("stores", {}).get("count", 0) for c in index["countries"].values())
    notes = (f"{len(index['countries'])} countries, {stores} shops. "
             "Shops: © OpenStreetMap contributors, ODbL 1.0. See README.md and LICENSE-DATA.")
    gh("release", "create", tag, "--draft", "--target", os.environ["GITHUB_SHA"], "--title", tag, "--notes", notes)
    upload(tag, files)
    with tempfile.TemporaryDirectory() as copy:
        copy = Path(copy)
        download(tag, copy)
        if {p.name: digest(p) for p in files} != {p.name: digest(p) for p in copy.iterdir()}:
            raise SystemExit(f"the draft {tag} differs from the files of this run, it was not published")
    gh("release", "edit", tag, "--draft=false", "--latest")
    print(f"published {tag} with {len(files)} files")


def outdated(all_releases):
    """Tags of all releases but the last ones, and of drafts that a failed run left behind."""
    return [r["tag_name"] for r in all_releases if r["draft"]] + [r["tag_name"] for r in published(all_releases)[KEEP:]]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    steps = parser.add_subparsers(dest="step", required=True)
    steps.add_parser("previous").add_argument("folder", type=Path)
    steps.add_parser("next-tag")
    step = steps.add_parser("publish")
    step.add_argument("folder", type=Path)
    step.add_argument("tag")
    steps.add_parser("clean")
    args = parser.parse_args()
    if args.step == "previous":
        previous(args.folder)
    elif args.step == "next-tag":
        tags = {r["tag_name"] for r in releases()}
        print(next_tag(tags, datetime.datetime.now(datetime.timezone.utc).date()))
    elif args.step == "publish":
        publish(args.folder, args.tag)
    else:
        for tag in outdated(releases()):
            gh("release", "delete", tag, "--yes", "--cleanup-tag")
            print(f"deleted {tag}")


if __name__ == "__main__":
    main()
