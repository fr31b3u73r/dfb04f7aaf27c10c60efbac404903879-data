#!/usr/bin/env python3
"""Collect all shops with brand:wikidata, with the centre of their outline, from a planet file cut into parts.

A way only lists node ids and a relation only lists way ids, but the file is sorted nodes, ways, relations. Read from
front to back it takes three passes (relations, then their ways, then the nodes of all ways). We therefore go from
back to front, one step per kind, and every byte is downloaded exactly once:

    relations   part r        brand relations                             -> ids of member ways and nodes
    ways        parts w       brand ways + member ways                    -> ids of nodes
    nodes       parts n       brand nodes + coordinates of needed nodes
    join        no download   centres of ways and relations               -> brands.jsonl.gz

A step reads its local file twice, once per filter. That costs seconds, not a download.
"""
import argparse
import gzip
import json
import time
from pathlib import Path

import numpy as np
import osmium
from osmium.filter import IdFilter, KeyFilter

import planet
from shoptypes import types_of

TAGS = ("brand:wikidata", "brand", "name", "shop", "amenity", "leisure", "tourism", "opening_hours", "addr:street",
        "addr:place", "addr:housenumber", "addr:city")
KIND = {"n": osmium.osm.NODE, "w": osmium.osm.WAY, "r": osmium.osm.RELATION}


def write_lines(path, rows):
    # A fixed time stamp and no file name keep the bytes the same for the same content.
    with open(path, "wb") as raw, gzip.GzipFile("", "wb", 6, raw, mtime=0) as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode() + b"\n")


def read_lines(path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            yield json.loads(line)


def read_all(folder, pattern):
    for path in sorted(Path(folder).glob(pattern)):
        yield from read_lines(path)


def with_brand(pbf, kind):
    """(object, tags) of all shops with a brand id."""
    for o in osmium.FileProcessor(str(pbf), KIND[kind]).with_filter(KeyFilter("brand:wikidata")):
        tags = {k: o.tags[k] for k in TAGS if k in o.tags}
        if tags.get("brand:wikidata") and types_of(tags):
            yield o, tags


def with_ids(pbf, kind, ids):
    return osmium.FileProcessor(str(pbf), KIND[kind]).with_filter(IdFilter(ids)) if len(ids) else ()


def scan_relations(pbf, out):
    """One row per relation: id, tags, member nodes and ways in order. Inner rings do not count for the centre."""
    write_lines(out / "relations.jsonl.gz", (
        {"id": o.id, "tags": tags, "members": [[m.type, m.ref] for m in o.members
                                               if m.type == "n" or m.type == "w" and m.role != "inner"]}
        for o, tags in with_brand(pbf, "r")))


def scan_ways(pbf, folder, out, name):
    """One row per way: id and nodes, with tags if it is a shop itself."""
    members = {ref for r in read_all(folder, "relations*.jsonl.gz") for t, ref in r["members"] if t == "w"}

    def rows():
        for o, tags in with_brand(pbf, "w"):
            yield {"id": o.id, "tags": tags, "nodes": [n.ref for n in o.nodes]}
        for o in with_ids(pbf, "w", members):
            yield {"id": o.id, "nodes": [n.ref for n in o.nodes]}
    write_lines(out / f"ways-{name}.jsonl.gz", rows())


def needed_nodes(folder):
    """Sorted ids of all nodes that ways and relations need, merged from all earlier steps."""
    ids = {ref for r in read_all(folder, "relations*.jsonl.gz") for t, ref in r["members"] if t == "n"}
    for way in read_all(folder, "ways-*.jsonl.gz"):
        ids.update(way["nodes"])
    return np.array(sorted(ids), dtype=np.int64)


def scan_nodes(pbf, folder, out, name):
    """Shops that are nodes, and the coordinates of the needed nodes in units of 1e-7 degrees."""
    write_lines(out / f"nodes-{name}.jsonl.gz", (
        {"id": o.id, "tags": tags, "lon": o.location.x, "lat": o.location.y}
        for o, tags in with_brand(pbf, "n") if o.location.valid()))
    rows = np.fromiter(((o.id, o.location.x, o.location.y) for o in with_ids(pbf, "n", needed_nodes(folder).tolist())
                        if o.location.valid()), dtype=[("id", "i8"), ("x", "i4"), ("y", "i4")])
    np.save(out / f"places-{name}.npy", rows)


def centroid(points):
    """Centre of the area of a closed ring, otherwise the mean of the points."""
    if len(points) > 3 and points[0] == points[-1]:
        x0, y0 = points[0]
        area = cx = cy = 0.0
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            ax, ay, bx, by = ax - x0, ay - y0, bx - x0, by - y0
            cross = ax * by - bx * ay
            area += cross
            cx += (ax + bx) * cross
            cy += (ay + by) * cross
        if abs(area) > 1e-12:
            return x0 + cx / (3 * area), y0 + cy / (3 * area)
    unique = list(dict.fromkeys(points))
    return sum(p[0] for p in unique) / len(unique), sum(p[1] for p in unique) / len(unique)


def join(folder, date, target):
    """Bring all steps together: first a line with the date, then nodes, ways and relations by id."""
    folder = Path(folder)
    files = sorted(folder.glob("places-*.npy"))
    places = np.concatenate([np.load(p) for p in files]) if files else np.empty(0, [("id", "i8"), ("x", "i4"), ("y", "i4")])
    places.sort(order="id")

    def points(refs):
        refs = np.array(refs, dtype=np.int64)
        at = np.searchsorted(places["id"], refs)
        at = at[(at < len(places)) & (places["id"][np.minimum(at, len(places) - 1)] == refs)] if len(places) else at[:0]
        return [(x / 1e7, y / 1e7) for x, y in zip(places["x"][at].tolist(), places["y"][at].tolist())]

    ways, way_nodes = {}, {}
    for w in read_all(folder, "ways-*.jsonl.gz"):
        if "tags" in w:
            ways[w["id"]] = w
        else:
            way_nodes[w["id"]] = w["nodes"]

    def shop(kind, o, lon, lat):
        return {"t": kind, "id": o["id"], "lon": round(lon, 7), "lat": round(lat, 7), "tags": o["tags"]}

    def rows():
        yield {"date": date}
        for n in sorted(read_all(folder, "nodes-*.jsonl.gz"), key=lambda n: n["id"]):
            yield shop("n", n, n["lon"] / 1e7, n["lat"] / 1e7)
        for _, w in sorted(ways.items()):
            if found := points(w["nodes"]):
                yield shop("w", w, *centroid(found))
        for r in sorted(read_all(folder, "relations*.jsonl.gz"), key=lambda r: r["id"]):
            found = []
            for t, ref in r["members"]:
                found += points([ref] if t == "n" else way_nodes.get(ref, []))
            if found:
                yield shop("r", r, *centroid(list(dict.fromkeys(found))))
    write_lines(target, rows())


def run_step(kind, pbf, folder, out, name):
    if kind == "r":
        scan_relations(pbf, out)
    elif kind == "w":
        scan_ways(pbf, folder, out, name)
    else:
        scan_nodes(pbf, folder, out, name)


def extract_file(pbf, folder, target):
    """All steps on one complete local file."""
    date = planet.file_date(planet.read_header(planet.Local(pbf)))
    for kind in "rwn":
        run_step(kind, pbf, folder, folder, "1")
    join(folder, date, target)


def main():
    parser = argparse.ArgumentParser(description="One step of the extraction")
    parser.add_argument("step", choices=("part", "join"))
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--part", type=int, help="number of the part, for the step part")
    parser.add_argument("--work", type=Path, required=True, help="folder with the results of the earlier steps")
    parser.add_argument("--out", type=Path, required=True, help="folder, or the target file of join")
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text())
    if args.step == "join":
        join(args.work, plan["date"], args.out)
        return
    part = next(p for p in plan["parts"] if p["id"] == args.part)
    args.out.mkdir(parents=True, exist_ok=True)
    pbf = args.out / "part.osm.pbf"
    started = time.time()
    planet.download(plan, part, pbf)
    loaded = time.time()
    try:
        run_step(part["kind"], pbf, args.work, args.out, f"{part['id']:02d}")
    finally:
        pbf.unlink()
    size = (part["end"] - part["start"]) / 1e6
    print(f"part {part['id']} ({part['kind']}): {size:.0f} MB, download {loaded - started:.0f} s, "
          f"filter {time.time() - loaded:.0f} s")


if __name__ == "__main__":
    main()
