#!/usr/bin/env python3
"""Find the newest planet file and cut it at blob boundaries, using HTTP ranges only.

A PBF file is a list of blobs, each with its own length, so any run of whole blobs behind the header blob is a valid
PBF file. A blob belongs to the part in which it starts. All cuts are fixed once by `plan`, which is why neighbouring
parts can neither lose nor repeat a blob.

The planet is sorted by nodes, ways, relations. `plan` looks up where the ways and the relations begin and returns
parts of one kind each. extract.py explains why.
"""
import argparse
import concurrent.futures
import datetime
import json
import os
import re
import struct
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import osmium

BUCKET = "https://osm-planet-eu-central-1.s3.dualstack.eu-central-1.amazonaws.com"
USER_AGENT = "osm-brand-directory/1.0"
CHUNK = 64 << 20
CONNECTIONS = 6
TRIES = 8
KINDS = "nwr"


class Remote:
    """Byte ranges of a file on a web server. The ETag makes sure that all ranges come from the same version."""

    def __init__(self, url, size=None, etag=None):
        self.url, self.etag = url, etag
        if size is None:
            with self.open(0, 1) as r:
                size, self.etag = int(r.headers["Content-Range"].split("/")[1]), r.headers.get("ETag")
        self.size = size

    def open(self, start, end):
        headers = {"Range": f"bytes={start}-{end - 1}", "User-Agent": USER_AGENT}
        if self.etag:
            headers["If-Match"] = self.etag
        response = urllib.request.urlopen(urllib.request.Request(self.url, headers=headers), timeout=60)
        if response.status != 206:
            raise RuntimeError(f"{self.url} does not support ranges, status {response.status}")
        return response

    def stream(self, start, end):
        """Yield the bytes of a range. After an error it goes on where it stopped."""
        failures = 0
        while start < end:
            try:
                with self.open(start, end) as r:
                    while block := r.read(1 << 20):
                        yield block
                        start += len(block)
                        failures = 0
                if start < end:
                    raise ConnectionError(f"connection closed at byte {start}")
            except (OSError, urllib.error.URLError) as problem:
                failures += 1
                gone = isinstance(problem, urllib.error.HTTPError) and problem.code in (403, 404, 412, 416)
                if gone or failures >= TRIES:
                    raise
                time.sleep(min(60, 2 ** failures))

    def read(self, start, end):
        return b"".join(self.stream(start, min(end, self.size)))


class Local:
    """The same for a file on disk."""

    def __init__(self, path):
        self.url, self.etag, self.size = str(path), None, os.path.getsize(path)

    def stream(self, start, end):
        with open(self.url, "rb") as f:
            f.seek(start)
            while start < end:
                block = f.read(min(1 << 20, end - start))
                yield block
                start += len(block)

    def read(self, start, end):
        return b"".join(self.stream(start, min(end, self.size)))


def open_source(url, size=None, etag=None):
    return Remote(url, size, etag) if url.startswith("https://") else Local(url)


def varint(data, i):
    result = shift = 0
    while True:
        byte = data[i]
        i += 1
        result |= (byte & 127) << shift
        shift += 7
        if byte < 128:
            return result, i


def blob_at(data, i):
    """(type, end) of the blob whose length prefix is at i. None if there is none or its header is cut off."""
    if i < 0 or i + 4 > len(data):
        return None
    length, = struct.unpack_from(">I", data, i)
    if not 8 < length < 200 or i + 4 + length > len(data):
        return None
    j, end = i + 4, i + 4 + length
    kind = size = None
    try:
        while j < end:
            tag, j = varint(data, j)
            if tag >> 3 == 3 and tag & 7 == 0:
                size, j = varint(data, j)
            elif tag & 7 == 2:
                n, j = varint(data, j)
                if tag >> 3 == 1:
                    kind = data[j:j + n]
                j += n
            else:
                return None
    except IndexError:
        return None
    return (kind, end + size) if j == end and kind in (b"OSMData", b"OSMHeader") and size else None


def align(source, position):
    """Start of the first blob at or after `position`, or the file size."""
    window = 1 << 18
    while position < source.size:
        data = source.read(position, position + window)
        k = -1
        while (k := data.find(b"OSMData", k + 1)) >= 0:
            # Before the name come 4 bytes length, the field tag and the length of the name.
            found = blob_at(data, k - 6)
            if found:
                follower = position + found[1]
                # The name could be part of the content, so the next blob has to fit as well.
                if follower == source.size or blob_at(source.read(follower, follower + 256), 0):
                    return position + k - 6
        if position + window >= source.size:
            return source.size
        window *= 4
    return source.size


def blob_end(source, start):
    return start + blob_at(source.read(start, start + 256), 0)[1]


def kinds_in(source, header, start):
    """Kinds of objects in the blob at `start`, like "n" or "nw"."""
    data = header + source.read(start, blob_end(source, start))
    found = set()
    for o in osmium.FileProcessor(osmium.io.FileBuffer(data, "osm.pbf")):
        found.add("n" if o.is_node() else "w" if o.is_way() else "r")
    return "".join(k for k in KINDS if k in found)


def first_blob_of(source, header, kinds, low):
    """Start of the first blob that contains one of `kinds`. Binary search, as the file is sorted."""
    high = source.size
    while high - low > 1 << 20:
        middle = align(source, (low + high) // 2)
        if middle >= high:
            break
        if set(kinds) & set(kinds_in(source, header, middle)):
            high = middle
        else:
            low = blob_end(source, middle)
    while low < high and not set(kinds) & set(kinds_in(source, header, low)):
        low = blob_end(source, low)
    return low


def read_header(source):
    data = source.read(0, 1 << 20)
    found = blob_at(data, 0)
    if not found or found[0] != b"OSMHeader":
        raise ValueError(f"{source.url} is not a PBF file")
    return data[:found[1]]


def file_date(header):
    info = osmium.io.Reader(osmium.io.FileBuffer(header, "osm.pbf")).header()
    if info.get("sorting") != "Type_then_ID":
        raise ValueError("the file is not sorted by type and id")
    date = info.get("osmosis_replication_timestamp") or info.get("timestamp")
    if not re.match(r"\d{4}-\d\d-\d\d", date or ""):
        raise ValueError("the file has no date")
    return date[:10]


def split(source, start, end, parts):
    """Cut a range into parts of about the same size. Fewer if there are not enough blobs."""
    cuts = [start] + [align(source, start + (end - start) * i // parts) for i in range(1, parts)] + [end]
    cuts = sorted({min(c, end) for c in cuts})
    return list(zip(cuts, cuts[1:]))


def plan(source, parts=12):
    """Parts of nodes and ways, `parts` in total, then one extra part with all relations, about 1 GB of the planet."""
    header = read_header(source)
    ways = first_blob_of(source, header, "wr", len(header))
    relations = first_blob_of(source, header, "r", ways)
    # A mixed blob at the border goes to both sides. Each side reads its own kind only.
    ends = {}
    for name, border in (("n", ways), ("w", relations)):
        mixed = border < source.size and name in kinds_in(source, header, border)
        ends[name] = blob_end(source, border) if mixed else border
    way_parts = min(max(1, round(parts * (ends["w"] - ways) / max(1, relations))), parts - 1)
    result = []
    for kind, start, end, number in (("n", len(header), ends["n"], parts - way_parts),
                                     ("w", ways, ends["w"], way_parts), ("r", relations, source.size, 1)):
        result += [{"kind": kind, "start": a, "end": b} for a, b in split(source, start, end, number)]
    return {"url": source.url, "size": source.size, "etag": source.etag, "date": file_date(header),
            "header": len(header), "parts": [{"id": i, **p} for i, p in enumerate(result, 1)]}


def download(plan_data, part, target):
    """Write header blob and blobs of a part to `target`, with several connections, and check the chain of blobs."""
    source = open_source(plan_data["url"], plan_data["size"], plan_data["etag"])
    header = source.read(0, plan_data["header"])
    start, end = part["start"], part["end"]
    stop = threading.Event()

    def fetch(chunk):
        position = chunk
        for block in source.stream(chunk, min(chunk + CHUNK, end)):
            if stop.is_set():
                return
            os.pwrite(f.fileno(), block, len(header) + position - start)
            position += len(block)

    with open(target, "wb") as f:
        f.write(header)
        f.flush()
        f.truncate(len(header) + end - start)
        with concurrent.futures.ThreadPoolExecutor(CONNECTIONS) as pool:
            try:
                list(pool.map(fetch, range(start, end, CHUNK)))
            except BaseException:
                stop.set()
                raise
    check_chain(target)


def check_chain(path):
    """Walk over all blobs of a file and return their number. The last one has to end with the file."""
    size, position, count = os.path.getsize(path), 0, 0
    with open(path, "rb") as f:
        while position < size:
            f.seek(position)
            found = blob_at(f.read(256), 0)
            if not found or (count > 0) != (found[0] == b"OSMData"):
                raise ValueError(f"{path}: no blob at byte {position}")
            position += found[1]
            count += 1
    if position != size:
        raise ValueError(f"{path}: last blob is cut off")
    return count


def newest(today=None):
    """Address of the newest planet file. The bucket offers a file some days after its date."""
    year = (today or datetime.date.today()).year
    for y in (year, year - 1):
        request = urllib.request.Request(f"{BUCKET}/?list-type=2&prefix=planet/pbf/{y}/planet-",
                                         headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=60) as r:
            keys = re.findall(r"<Key>(planet/pbf/\d{4}/planet-\d{6}\.osm\.pbf)</Key>", r.read().decode())
        if keys:
            return f"{BUCKET}/{max(keys)}"
    raise RuntimeError("no planet file found")


def matrix(plan_data, only=""):
    """Lines for the output of a workflow job: numbers of the way parts, node parts and relations."""
    chosen = {int(x) for x in only.split(",") if x.strip()}
    ids = {k: [p["id"] for p in plan_data["parts"] if p["kind"] == k and (not chosen or p["id"] in chosen)] for k in "wn"}
    if not ids["w"] or not ids["n"]:
        raise SystemExit("choose at least one part with nodes and one with ways")
    relations = next(p["id"] for p in plan_data["parts"] if p["kind"] == "r")
    return f"ways={json.dumps(ids['w'])}\nnodes={json.dumps(ids['n'])}\nrelations={relations}\n"


def main():
    parser = argparse.ArgumentParser(description="Plan the parts of the newest planet file")
    parser.add_argument("--source", help="address or file instead of the newest planet")
    parser.add_argument("--parts", type=int, default=12)
    parser.add_argument("--only", default="", help="for a trial: only these parts, like 1,12")
    parser.add_argument("--matrix", type=Path, help="append the numbers of the parts to this file")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = plan(open_source(args.source or newest()), args.parts)
    args.out.write_text(json.dumps(result, indent=1) + "\n")
    if args.matrix:
        with open(args.matrix, "a") as f:
            f.write(matrix(result, args.only))
    print(result["url"], result["date"])
    for p in result["parts"]:
        print(f"part {p['id']:2d} {p['kind']} {(p['end'] - p['start']) / 1e9:6.2f} GB")


if __name__ == "__main__":
    main()
