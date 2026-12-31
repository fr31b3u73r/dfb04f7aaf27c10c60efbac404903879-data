"""Shops of a country: address and hours, duplicates, binary format (see FORMAT.md)."""
import collections
import math
import struct
import zlib

DEDUPE_METERS = 60
HEADER = struct.Struct("<4sHHIHII")


def address(tags):
    street = tags.get("addr:street") or tags.get("addr:place") or ""
    line = f"{street} {tags.get('addr:housenumber', '')}".strip()
    return ", ".join(p for p in (line, tags.get("addr:city", "")) if p)


def to_store(shop):
    hours = shop["tags"].get("opening_hours", "")
    return {"type": shop["t"], "id": shop["id"], "lat": shop["lat"], "lon": shop["lon"],
            "address": address(shop["tags"])[:120], "hours": hours if len(hours) <= 200 else ""}


def meters(a, b):
    k = math.cos(math.radians((a["lat"] + b["lat"]) / 2))
    # The shorter way round, for places at the 180th meridian.
    east = abs(a["lon"] - b["lon"])
    return math.hypot(a["lat"] - b["lat"], min(east, 360 - east) * k) * 111_195


def dedupe(stores):
    """Of all objects of a chain within 60 m keep the one with the most details."""
    stores.sort(key=lambda s: (not s["hours"], not s["address"], s["type"] != "w", s["type"], s["id"]))
    grid = collections.defaultdict(list)
    kept = []
    for s in stores:
        y = int(s["lat"] // 0.002)
        # Degrees of longitude get shorter towards the poles, so the search gets wider.
        reach = 1 + int(DEDUPE_METERS / 111_195 / 0.002 / max(0.02, math.cos(math.radians(s["lat"]))))
        x = int(s["lon"] // 0.002)
        near = next((o for dy in (-1, 0, 1) for dx in range(-reach, reach + 1) for o in grid.get((y + dy, x + dx), ())
                     if meters(s, o) <= DEDUPE_METERS), None)
        if near:
            near["address"] = near["address"] or s["address"]
            near["hours"] = near["hours"] or s["hours"]
        else:
            grid[(y, x)].append(s)
            kept.append(s)
    return kept


def encode(date, per_chain):
    """The stores file. `date` is yyyy-mm-dd."""
    keys = sorted(per_chain)
    strings = {"": 0}

    def intern(text):
        return strings.setdefault(text, len(strings))

    rows = [(round(s["lat"] * 1e6), round(s["lon"] * 1e6), m, s) for m, key in enumerate(keys) for s in per_chain[key]]
    # Neighbours next to each other, which compresses better. The id makes the order unique.
    rows.sort(key=lambda r: (r[0] // 50_000, r[1] // 80_000, r[2], r[0], r[1], r[3]["type"], r[3]["id"]))
    addresses = [intern(r[3]["address"]) for r in rows]
    hours = [intern(r[3]["hours"]) for r in rows]
    n = len(rows)
    out = bytearray(HEADER.pack(b"VBST", 1, 0, int(date.replace("-", "")), len(keys), len(strings), n))
    for key in keys:
        raw = key.encode()
        out += struct.pack("<B", len(raw)) + raw
    for text in strings:
        raw = text.encode()
        out += struct.pack("<H", len(raw)) + raw
    out += struct.pack(f"<{n}i", *(r[0] for r in rows))
    out += struct.pack(f"<{n}i", *(r[1] for r in rows))
    out += struct.pack(f"<{n}H", *(r[2] for r in rows))
    out += struct.pack(f"<{n}I", *addresses)
    out += struct.pack(f"<{n}I", *hours)
    compressor = zlib.compressobj(9, zlib.DEFLATED, -15)
    return compressor.compress(bytes(out)) + compressor.flush()


def decode(data):
    """(date as yyyymmdd, [(key, latitude, longitude, address, hours)])"""
    data = zlib.decompress(data, -15)
    magic, version, _, date, key_count, string_count, n = HEADER.unpack_from(data)
    if magic != b"VBST" or version != 1:
        raise ValueError("not a stores file of version 1")
    at = HEADER.size

    def texts(count, prefix):
        nonlocal at
        result = []
        for _ in range(count):
            length, = struct.unpack_from(prefix, data, at)
            at += struct.calcsize(prefix)
            result.append(data[at:at + length].decode())
            at += length
        return result

    def column(kind):
        nonlocal at
        values = struct.unpack_from(f"<{n}{kind}", data, at)
        at += struct.calcsize(f"<{n}{kind}")
        return values

    keys, strings = texts(key_count, "<B"), texts(string_count, "<H")
    lat, lon, chain, addresses, hours = (column(k) for k in "iiHII")
    if at != len(data):
        raise ValueError("stores file has the wrong length")
    return date, [(keys[chain[i]], lat[i] / 1e6, lon[i] / 1e6, strings[addresses[i]], strings[hours[i]]) for i in range(n)]


def content(data):
    """The uncompressed file without its date, for comparing two versions."""
    raw = bytearray(zlib.decompress(data, -15))
    raw[8:12] = bytes(4)
    return bytes(raw)
