"""Assign shops to countries with the borders of country-coder."""
import json

import numpy as np
import shapely
from shapely.geometry import shape


class Borders:
    def __init__(self, path):
        with open(path, encoding="utf-8") as f:
            features = [x for x in json.load(f)["features"] if x["geometry"]]
        features = [(code_of(x["properties"]), shape(x["geometry"])) for x in features]
        self.codes = [code for code, _ in features if code]
        self.shapes = [polygon for code, polygon in features if code]
        for polygon in self.shapes:
            shapely.prepare(polygon)
        self.tree = shapely.STRtree(self.shapes)

    def assign(self, longitudes, latitudes):
        """Country code per point, None on the high seas."""
        points, areas = self.tree.query(shapely.points(longitudes, latitudes), predicate="intersects")
        result = [None] * len(longitudes)
        # A point exactly on a border touches two countries. The first one in the file wins, always the same way.
        for i, j in sorted(zip(points.tolist(), areas.tolist()), reverse=True):
            result[i] = self.codes[j]
        return result


def code_of(properties):
    """ISO code of an area. Places like Hong Kong or Puerto Rico have their own, as they do in iOS.

    Codes that ISO only reserves (IC for the Canary Islands) count for the country behind them.
    """
    own, country = properties.get("iso1A2"), properties.get("country")
    if own and (properties.get("isoStatus") != "excRes" or not country):
        return own
    return country


def region_codes(path):
    """Country code -> all lower case codes that the name-suggestion-index may use for it, such as "150" for Europe."""
    result = {}
    with open(path, encoding="utf-8") as f:
        for feature in json.load(f)["features"]:
            p = feature["properties"]
            for code in {p.get("iso1A2"), p.get("country"), code_of(p)} - {None}:
                result.setdefault(code, {code.lower(), "001"}).update(g.lower() for g in p.get("groups", []))
    return result


def in_batches(rows, size=100_000):
    batch = []
    for row in rows:
        batch.append(row)
        if len(batch) == size:
            yield batch
            batch = []
    if batch:
        yield batch


def with_country(shops, borders):
    """(country or None, shop) for every shop."""
    for batch in in_batches(shops):
        codes = borders.assign(np.array([s["lon"] for s in batch]), np.array([s["lat"] for s in batch]))
        yield from zip(codes, batch)
