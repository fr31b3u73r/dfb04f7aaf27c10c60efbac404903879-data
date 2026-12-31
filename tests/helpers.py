"""A small PBF file with many blobs, and small stand-ins for the two source files."""
import json
import random
import sys
import tempfile
from pathlib import Path

import osmium
from osmium.osm.mutable import Node, Relation, Way

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "build"))
import planet  # noqa: E402

DATE = "2026-12-28T00:00:00Z"


def pbf_bytes(objects):
    header = osmium.io.Header()
    header.set("sorting", "Type_then_ID")
    header.set("osmosis_replication_timestamp", DATE)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "x.osm.pbf"
        with osmium.SimpleWriter(str(path), header=header) as writer:
            for o in objects:
                writer.add(o)
        return path.read_bytes()


def write_pbf(path, objects, per_blob=7):
    """One blob per `per_blob` objects. Borders between kinds are ignored, so blobs can be mixed."""
    empty = pbf_bytes([])
    header = empty[:planet.blob_at(empty, 0)[1]]
    out = header
    for i in range(0, len(objects), per_blob):
        out += pbf_bytes(objects[i:i + per_blob])[len(header):]
    path.write_bytes(out)


def sample(seed=1):
    """Nodes on a grid near 10 E / 50 N, shops as nodes, ways and relations whose parts are spread over the file."""
    rng = random.Random(seed)
    nodes, ways, relations = [], [], []

    def node(lon, lat, tags=None):
        nodes.append(Node(id=len(nodes) + 1, location=(round(lon, 7), round(lat, 7)), tags=tags or {}))
        return len(nodes)

    def square(lon, lat, size):
        corners = [(lon, lat), (lon + size, lat), (lon + size, lat + size), (lon, lat + size)]
        return [node(*c) for c in corners]

    shop = {"shop": "supermarket", "brand": "Testax", "brand:wikidata": "Q1"}
    for i in range(150):
        node(10 + rng.random(), 50 + rng.random(), shop | {"name": f"Testax {i}"} if i % 5 == 0 else None)
    squares = [square(10 + i / 100, 51, 0.001) for i in range(30)]
    order = list(range(30))
    rng.shuffle(order)
    for i in order:
        ways.append(Way(id=len(ways) + 1, nodes=squares[i] + squares[i][:1], tags=shop if i % 2 else {}))
    outer, inner = square(10.5, 52, 0.004), square(10.5, 52, 0.001)
    # The outer ring consists of two open ways, one with a low and one with a high id.
    ways.insert(0, Way(id=0, nodes=outer[:3], tags={}))
    ways.append(Way(id=len(ways) + 1, nodes=outer[2:] + outer[:1], tags={}))
    ways.append(Way(id=len(ways) + 1, nodes=inner + inner[:1], tags={}))
    last = ways[-1].id
    for o in ways:
        o.id += 1
    for i in range(20):
        relations.append(Relation(id=i + 1, members=[("n", 1, "")], tags={"type": "site"}))
    relations.append(Relation(id=21, tags=shop | {"type": "multipolygon"},
                              members=[("w", 1, "outer"), ("w", last, "outer"), ("w", last + 1, "inner")]))
    return nodes + ways + relations


def write_sources(folder):
    """A tiny brand index and two square countries that touch at 10.5 degrees east."""
    def item(name, wikidata, **more):
        return {"displayName": name, "locationSet": {"include": ["001"]},
                "tags": {"brand": name, "name": name, "brand:wikidata": wikidata}} | more
    nsi = {"nsi": {
        "brands/shop/supermarket": {"items": [item("Testax", "Q1", matchNames=["testax market", "testamarkt"]),
                                              item("Big", "Q2"), item("Big Express", "Q3")]},
        "brands/amenity/fuel": {"items": [item("Big Fuel", "Q4")]},
        "brands/amenity/atm": {"items": [item("Money", "Q5")]}}}

    def area(code, west, east):
        ring = [[west, 49], [east, 49], [east, 53], [west, 53], [west, 49]]
        return {"properties": code, "geometry": {"type": "MultiPolygon", "coordinates": [[ring]]}}
    borders = {"features": [area({"iso1A2": "DE"}, 9, 10.5), area({"iso1A2": "AT"}, 10.5, 12),
                            area({"iso1A2": "HK", "country": "CN"}, 20, 21),
                            area({"iso1A2": "IC", "country": "ES", "isoStatus": "excRes"}, 22, 23)]}
    (folder / "nsi.json").write_text(json.dumps(nsi))
    (folder / "borders.json").write_text(json.dumps(borders))
    return folder / "nsi.json", folder / "borders.json"


def shop(number, wikidata, lat=50.0, lon=10.0, kind="n", **tags):
    tags = {"shop": "supermarket"} | {k.replace("__", ":"): v for k, v in tags.items()} | {"brand:wikidata": wikidata}
    return {"t": kind, "id": number, "lat": lat, "lon": lon, "tags": tags}


class Folder:
    """A temporary folder for setUp()."""

    def __init__(self, case):
        folder = tempfile.TemporaryDirectory()
        case.addCleanup(folder.cleanup)
        self.path = Path(folder.name)

    def make(self, name):
        (self.path / name).mkdir()
        return self.path / name
