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
import sys
import tempfile
import time
from pathlib import Path

TAG = re.compile(r"data-\d{10}")
AUTHOR = "github-actions[bot]"
KEEP = 3
BATCH = 25
TRIES = 8
CHECKS = 5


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


def differences(tag, files):
    """Names of files that are missing, additional or different in a release, with the reason."""
    with tempfile.TemporaryDirectory() as copy:
        copy = Path(copy)
        download(tag, copy)
        here, there = ({p.name: digest(p) for p in some} for some in (files, copy.iterdir()))
    return {name: "missing" if name not in there else "additional" if name not in here else "different"
            for name in sorted(here.keys() | there.keys()) if here.get(name) != there.get(name)}


def verify(tag, files):
    """GitHub may not list all files yet right after uploading, so look again before giving up."""
    for attempt in range(CHECKS):
        found = differences(tag, files)
        if not found:
            return
        text = f"{len(found)} of {len(files)} files: " + ", ".join(f"{name} {why}" for name, why in list(found.items())[:20])
        print(f"check {attempt + 1} of {CHECKS}, {text}", flush=True)
        if attempt == CHECKS - 1:
            raise SystemExit(f"the draft {tag} differs from the files of this run, it was not published. {text}")
        time.sleep(20 * 2 ** attempt)
        if attempt == CHECKS - 2:
            upload(tag, [p for p in files if p.name in found])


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


def delete_draft(release):
    """By id: a draft can have the tag of a published release, and has no git tag of its own."""
    gh("api", "--method", "DELETE", f"repos/{os.environ['GITHUB_REPOSITORY']}/releases/{release['id']}")


def publish(folder, tag):
    """Can be repeated: the job gets the same tag again when a failed run is started once more."""
    if not TAG.fullmatch(tag):
        raise SystemExit(f"unexpected tag {tag}")
    files = [p for p in folder.iterdir() if p.is_file()]
    for old in [r for r in releases() if r["tag_name"] == tag]:
        if old["draft"]:
            delete_draft(old)
        elif not differences(tag, files):
            print(f"{tag} is already published")
            return
        else:
            raise SystemExit(f"{tag} is already published with other files, start a new run")
    index = json.loads((folder / "index.json").read_text())
    stores = sum(c.get("stores", {}).get("count", 0) for c in index["countries"].values())
    notes = (f"{len(index['countries'])} countries, {stores} shops. "
             "Shops: © OpenStreetMap contributors, ODbL 1.0. See README.md and LICENSE-DATA.")
    gh("release", "create", tag, "--draft", "--target", os.environ["GITHUB_SHA"], "--title", tag, "--notes", notes)
    upload(tag, files)
    verify(tag, files)
    gh("release", "edit", tag, "--draft=false", "--latest")
    print(f"published {tag} with {len(files)} files")


def clean():
    """Delete all releases but the last ones, and drafts that a failed run left behind."""
    found = releases()
    for old in [r for r in found if r["draft"]]:
        delete_draft(old)
        print(f"deleted the draft {old['tag_name']}")
    for old in published(found)[KEEP:]:
        gh("release", "delete", old["tag_name"], "--yes", "--cleanup-tag")
        print(f"deleted {old['tag_name']}")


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
        clean()


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, SystemExit) as problem:
        if str(problem) not in ("0", "2"):
            # Shown on the page of the run, not only in the log. On stderr, because next-tag prints its result.
            print("::error::" + str(problem).replace("\n", " "), file=sys.stderr)
        raise
