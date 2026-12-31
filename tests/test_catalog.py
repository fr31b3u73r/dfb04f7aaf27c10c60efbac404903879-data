import json
import unittest

from helpers import Folder, shop, write_sources

import build_all
import catalog
import countries
import curated
import extract
import stores


def spread(first, wikidata, count, **tags):
    """Shops 1 km apart from each other."""
    return [shop(first + i, wikidata, lat=50 + i / 100, **tags) for i in range(count)]


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self.folder = Folder(self)
        nsi, borders = write_sources(self.folder.path)
        self.brands = catalog.Brands(nsi)
        self.regions = countries.region_codes(borders)["DE"]
        self.overrides = self.folder.make("overrides")

    def write(self, name, merchants, exclude=()):
        (self.overrides / name).write_text(json.dumps({"merchants": merchants, "exclude": list(exclude)}))

    def build(self, shops, country="DE"):
        built, per_chain, self.notes = catalog.build(country, shops, self.brands, self.regions, self.overrides)
        return {m["key"]: m for m in built["merchants"]}, per_chain

    def test_three_shops_make_a_chain(self):
        built, per_chain = self.build(spread(1, "Q1", 3) + spread(10, "Q2", 2))
        self.assertEqual(built, {"Q1": {"key": "Q1", "name": "Testax", "aliases": ["testax market"],
                                        "category": "groceries", "wikidata": ["Q1"], "stores": 3}})
        self.assertEqual(len(per_chain["Q1"]), 3)

    def test_most_frequent_name_wins(self):
        shops = spread(1, "Q2", 2, brand="Big Express") + spread(10, "Q2", 5, brand="BIG", lon=11)
        self.assertEqual(self.build(shops)[0]["Q2"]["name"], "Big")

    def test_everyday_words_are_not_looked_up_in_text(self):
        for name in ("Kind", "ONLY", "Loro", "Giant"):
            self.assertTrue(catalog.is_frequent_word(name), name)
        for name in ("Hornbach", "Decathlon", "Das Futterhaus", "マツモトキヨシ"):
            self.assertFalse(catalog.is_frequent_word(name), name)
        shops = spread(1, "Q2", 3, brand="Kind")
        self.assertIs(self.build(shops)[0]["Q2"].get("matchesName"), False)
        self.write("de.json", [{"key": "kind", "wikidata": ["Q2"], "name": "Kind"}])
        self.assertNotIn("matchesName", self.build(shops)[0]["kind"])

    def test_side_brand_does_not_take_the_name_of_the_main_brand(self):
        built, _ = self.build(spread(1, "Q2", 5, brand="Big") + spread(10, "Q3", 4, brand="Big"))
        self.assertEqual([built[k]["name"] for k in ("Q2", "Q3")], ["Big", "Big Express"])

    def test_short_and_ordinary_names(self):
        for name, risky in (("dm", True), ("C&A", True), ("Target", True), ("REWE", False), ("7-11", True), ("7-Eleven", False), ("76", True),
                            ("全家", True), ("麦当劳", False), ("이마트", False), ("다소", True), ("O'Neill", False)):
            self.assertEqual(catalog.is_risky(name), risky, name)

    def test_type_has_to_fit(self):
        built, _ = self.build(spread(1, "Q1", 3, shop="car") + spread(10, "Q5", 5, shop="", amenity="atm"))
        self.assertEqual(built, {})

    def test_country_file_wins_field_by_field(self):
        self.write("_base.json", [{"key": "testax", "name": "Testax", "category": "groceries", "wikidata": ["Q1"],
                                   "colorHex": "ff0000", "symbol": "cart"}])
        self.write("de.json", [{"wikidata": ["Q1"], "name": "Testax DE", "matchesName": False}])
        built, per_chain = self.build(spread(1, "Q1", 1))
        self.assertEqual(built, {"testax": {"key": "testax", "name": "Testax DE", "category": "groceries",
                                           "wikidata": ["Q1"], "colorHex": "FF0000", "symbol": "cart",
                                           "matchesName": False, "popular": True, "stores": 1}})
        self.assertEqual(list(per_chain), ["testax"])

    def test_merge_by_key_comes_before_merge_by_id(self):
        base = [{"key": "a", "wikidata": ["Q1"]}, {"key": "b", "wikidata": ["Q2"]}]
        merged = curated.merge(base, [{"key": "b", "wikidata": ["Q1", "Q2"], "name": "B"}, {"key": "c", "name": "C"}])
        self.assertEqual([m.get("name") for m in merged], [None, "B", "C"])
        self.assertEqual(base[1], {"key": "b", "wikidata": ["Q2"]})

    def test_brands_without_shops(self):
        self.write("_base.json", [{"key": "everywhere", "name": "E", "category": "online"},
                                  {"key": "here", "name": "H", "category": "online", "countries": ["DE"]},
                                  {"key": "elsewhere", "name": "X", "category": "online", "countries": ["AT"]}])
        self.write("de.json", [{"key": "own", "name": "O", "category": "multi", "kind": "convertible"},
                               {"key": "gone", "name": "G", "category": "food", "wikidata": ["Q99"]}])
        built, _ = self.build([])
        self.assertEqual(set(built), {"everywhere", "here", "own"})
        self.assertNotIn("countries", built["here"])
        self.assertIn("gone", self.notes[0])

    def test_without_shops_flag(self):
        flagged = {"key": "app", "name": "App", "category": "electronics", "wikidata": ["Q1"], "withoutShops": True}
        self.write("_base.json", [flagged])
        built, _ = self.build([])
        self.assertEqual(built["app"], {"key": "app", "name": "App", "category": "electronics", "wikidata": ["Q1"],
                                        "popular": True})
        self.assertEqual(self.build(spread(1, "Q1", 1))[0]["app"]["stores"], 1)
        self.write("_base.json", [flagged | {"countries": ["AT"]}])
        self.assertEqual(self.build([])[0], {})

    def test_exclude(self):
        self.write("_base.json", [], ["Q1"])
        self.write("de.json", [], ["Q2"])
        built, _ = self.build(spread(1, "Q1", 3) + spread(10, "Q2", 3) + spread(20, "Q3", 3))
        self.assertEqual(list(built), ["Q3"])

    def test_key_of_another_country_is_used_here_too(self):
        self.write("at.json", [{"key": "big", "name": "Big AT", "category": "groceries", "wikidata": ["Q2"]}])
        built, _ = self.build(spread(1, "Q2", 3))
        self.assertEqual((built["big"]["name"], built["big"].get("popular")), ("Big", None))

    def test_base_catalog_takes_countries_from_the_data(self):
        self.write("_base.json", [
            {"key": "a", "name": "A", "category": "food", "wikidata": ["Q1"]},
            {"key": "b", "name": "B", "category": "food", "wikidata": ["Q2"], "countries": ["FR"]},
            {"key": "c", "name": "C", "category": "food", "wikidata": ["Q3"]},
            {"key": "d", "name": "D", "category": "food", "wikidata": ["Q4"], "withoutShops": True},
            {"key": "e", "name": "E", "category": "online"}])
        counts = {"DE": {"a": 3, "b": 9, "d": 9}, "AT": {"a": 12}, "CH": {"a": 2}}
        built, unknown = catalog.base_catalog(counts, self.overrides)
        self.assertEqual({m["key"]: m.get("countries") for m in built["merchants"]},
                         {"a": ["AT", "DE"], "b": ["FR"], "c": None, "d": None, "e": None})
        self.assertEqual(unknown, ["c"])
        self.assertNotIn("withoutShops", json.dumps(built))


class CountriesTest(unittest.TestCase):
    def setUp(self):
        self.folder = Folder(self)
        _, self.borders = write_sources(self.folder.path)

    def test_assignment(self):
        found = countries.Borders(self.borders).assign([10, 11, 10.5, 20.5, 22.5, 0], [50, 50, 50, 50, 50, 0])
        self.assertEqual(found, ["DE", "AT", "DE", "HK", "ES", None])

    def test_overlapping_extracts_count_once(self):
        first, second, work = self.folder.path / "1.gz", self.folder.path / "2.gz", self.folder.make("work")
        extract.write_lines(first, [{"date": "2026-12-28"}, shop(1, "Q1"), shop(2, "Q1", lon=11)])
        extract.write_lines(second, [{"date": "2026-12-29"}, shop(2, "Q1", lon=11), shop(2, "Q1", kind="w")])
        date, counts = build_all.split_by_country([first, second], countries.Borders(self.borders), work)
        self.assertEqual((date, dict(counts)), ("2026-12-29", {"DE": 2, "AT": 1}))


class StoresTest(unittest.TestCase):
    def store(self, number, lat, lon=10.0, hours="", address="", kind="n"):
        return {"type": kind, "id": number, "lat": lat, "lon": lon, "address": address, "hours": hours}

    def test_dedupe(self):
        near = 50 / 111_195
        kept = stores.dedupe([self.store(1, 50), self.store(2, 50 + near, hours="24/7"),
                              self.store(3, 50 + 3 * near, address="Weg 1")])
        self.assertEqual([s["id"] for s in kept], [2, 3])
        self.assertEqual(len(stores.dedupe([self.store(1, 50, address="Weg 1"), self.store(2, 50, hours="24/7")])), 1)
        merged = stores.dedupe([self.store(1, 50, address="Weg 1"), self.store(2, 50, hours="24/7")])[0]
        self.assertEqual((merged["address"], merged["hours"]), ("Weg 1", "24/7"))

    def test_dedupe_far_north(self):
        # 55 m to the east are more than one grid cell at 78 degrees.
        self.assertEqual(len(stores.dedupe([self.store(1, 78.0, 15.0019), self.store(2, 78.0, 15.0043)])), 1)

    def test_round_trip(self):
        chains = {"b": [self.store(1, -33.123456, 151.654321, "Mo-Fr 08:00-20:00", "Straße 1, 東京")],
                  "a": [self.store(2, 50.5, -0.000001), self.store(3, 50.6, 179.999999, "24/7")]}
        data = stores.encode("2026-12-28", chains)
        date, rows = stores.decode(data)
        self.assertEqual(date, 20261228)
        self.assertEqual(sorted(rows), [("a", 50.5, -0.000001, "", ""), ("a", 50.6, 179.999999, "", "24/7"),
                                        ("b", -33.123456, 151.654321, "Straße 1, 東京", "Mo-Fr 08:00-20:00")])
        turned = {k: v[::-1] for k, v in reversed(chains.items())}
        self.assertEqual(stores.encode("2026-12-28", turned), data)
        later = stores.encode("2027-01-03", chains)
        self.assertNotEqual(later, data)
        self.assertEqual(stores.content(later), stores.content(data))


if __name__ == "__main__":
    unittest.main()
