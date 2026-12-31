import json
import unittest

from helpers import Folder, sample, write_pbf

import extract
import planet


def blobs(data):
    """(start, bytes) of all blobs behind the header."""
    position = planet.blob_at(data, 0)[1]
    while position < len(data):
        end = planet.blob_at(data, position)[1]
        yield position, data[position:end]
        position = end


class PlanetTest(unittest.TestCase):
    def setUp(self):
        self.folder = Folder(self)
        self.pbf = self.folder.path / "all.osm.pbf"

    def test_no_blob_is_lost_or_doubled(self):
        for per_blob in (3, 7, 50):
            write_pbf(self.pbf, sample(), per_blob)
            data = self.pbf.read_bytes()
            everything = [b for _, b in blobs(data)]
            for parts in (2, 5, 12, 40):
                plan = planet.plan(planet.Local(self.pbf), parts)
                found = {}
                for part in plan["parts"]:
                    target = self.folder.path / "part.osm.pbf"
                    planet.download(plan, part, target)
                    found.setdefault(part["kind"], []).extend(b for _, b in blobs(target.read_bytes()))
                n, w, r = found["n"], found["w"], found["r"]
                # Blobs with two kinds lie on both sides of the border, all others exactly once.
                for left, right in ((n, w), (w, r)):
                    if left[-1] == right[0]:
                        right.pop(0)
                self.assertEqual(n + w + r, everything, (per_blob, parts))

    def test_every_position_leads_to_the_next_blob(self):
        write_pbf(self.pbf, sample()[:60])
        source = planet.Local(self.pbf)
        starts = [s for s, _ in blobs(self.pbf.read_bytes())] + [source.size]
        for position in range(starts[0], source.size + 1, 5):
            self.assertEqual(planet.align(source, position), next(s for s in starts if s >= position))

    def test_name_inside_a_blob_is_no_border(self):
        write_pbf(self.pbf, sample()[:20])
        data = self.pbf.read_bytes()
        fake = b"\x00\x00\x00\x0d\x0a\x07OSMData\x18\x05"
        first = planet.blob_at(data, 0)[1]
        self.pbf.write_bytes(data[:first] + fake + data[first:])
        self.assertEqual(planet.align(planet.Local(self.pbf), first - 1), first + len(fake))

    def test_parts_give_the_same_shops_as_the_whole_file(self):
        write_pbf(self.pbf, sample())
        whole, split = self.folder.make("whole"), self.folder.make("split")
        extract.extract_file(self.pbf, whole, whole / "brands.jsonl.gz")
        plan = planet.plan(planet.Local(self.pbf), 12)
        for kind in "rwn":
            for part in (p for p in plan["parts"] if p["kind"] == kind):
                pbf = split / "part.osm.pbf"
                planet.download(plan, part, pbf)
                extract.run_step(kind, pbf, split, split, str(part["id"]))
        extract.join(split, plan["date"], split / "brands.jsonl.gz")
        self.assertEqual((whole / "brands.jsonl.gz").read_bytes(), (split / "brands.jsonl.gz").read_bytes())

    def test_centres(self):
        write_pbf(self.pbf, sample())
        work = self.folder.make("work")
        extract.extract_file(self.pbf, work, work / "brands.jsonl.gz")
        date, *shops = extract.read_lines(work / "brands.jsonl.gz")
        self.assertEqual(date, {"date": "2026-12-28"})
        self.assertEqual([sum(s["t"] == t for s in shops) for t in "nwr"], [30, 15, 1])
        for way in (s for s in shops if s["t"] == "w"):
            self.assertAlmostEqual(way["lat"], 51.0005)
        relation = shops[-1]
        # Mean of the outer corners, without the hole.
        self.assertAlmostEqual(relation["lon"], 10.502)
        self.assertAlmostEqual(relation["lat"], 52.002)

    def test_matrix(self):
        write_pbf(self.pbf, sample())
        plan = planet.plan(planet.Local(self.pbf), 4)
        lines = dict(line.split("=") for line in planet.matrix(plan).splitlines())
        self.assertEqual(json.loads(lines["nodes"]) + json.loads(lines["ways"]) + [json.loads(lines["relations"])],
                         [p["id"] for p in plan["parts"]])
        with self.assertRaises(SystemExit):
            planet.matrix(plan, "1")


class CentroidTest(unittest.TestCase):
    def test_area_of_a_ring(self):
        # An L shape, where the mean of the corners would be wrong.
        ring = [(0, 0), (2, 0), (2, 1), (1, 1), (1, 2), (0, 2), (0, 0)]
        x, y = extract.centroid(ring)
        self.assertAlmostEqual(x, 5 / 6)
        self.assertAlmostEqual(y, 5 / 6)

    def test_open_line_and_single_point(self):
        self.assertEqual(extract.centroid([(0, 0), (2, 2)]), (1, 1))
        self.assertEqual(extract.centroid([(3, 4)]), (3, 4))


if __name__ == "__main__":
    unittest.main()
