import json
import unittest

from helpers import ROOT, Folder

import validate

GOOD = {"key": "shop", "name": "Shop", "category": "food", "wikidata": ["Q1"], "colorHex": "ff00aa", "symbol": "cart.fill",
        "redeemURL": "https://shop.example/card", "aliases": ["The Shop"], "matchesName": False}


class ValidateTest(unittest.TestCase):
    def setUp(self):
        self.path = Folder(self).path

    def errors(self, **files):
        paths = []
        for name, content in files.items():
            paths.append(self.path / f"{name}.json")
            paths[-1].write_text(content if isinstance(content, str) else json.dumps(content))
        return validate.validate(paths)[0]

    def test_good_files(self):
        self.assertEqual(self.errors(_base={"merchants": [GOOD | {"countries": ["DE", "XK"]}]},
                                     de={"merchants": [{"key": "shop", "name": "Laden"}], "exclude": ["Q9"]}), [])
        self.assertEqual(self.errors(fr={"merchants": [GOOD | {"withoutShops": True}]}), [])

    def test_each_mistake_is_found(self):
        for change in ({"nmae": "x"}, {"key": "Shop"}, {"key": 5}, {"key": "Q7"}, {"name": " Shop"}, {"category": "shoes"},
                       {"kind": "card"}, {"wikidata": ["q1"]}, {"wikidata": "Q1"}, {"wikidata": ["Q1", "Q1"]},
                       {"wikidata": []}, {"colorHex": "#ff00aa"}, {"colorHex": "ff0"}, {"symbol": "Cart"},
                       {"redeemURL": "http://shop.example"}, {"redeemURL": "https://"}, {"redeemURL": 1},
                       {"aliases": ["Shop"]}, {"aliases": []}, {"aliases": ["a", "a"]}, {"matchesName": "no"},
                       {"countries": ["DE"]}, {"withoutShops": False}):
            self.assertTrue(self.errors(de={"merchants": [GOOD | change]}), change)
        self.assertTrue(self.errors(_base={"merchants": [GOOD | {"countries": ["Germany"]}]}))
        self.assertTrue(self.errors(de={"merchants": [{"key": "x", "name": "X", "category": "food", "withoutShops": True}]}))

    def test_repeats(self):
        self.assertTrue(self.errors(de={"merchants": [GOOD, GOOD | {"wikidata": ["Q2"]}]}))
        self.assertTrue(self.errors(de={"merchants": [GOOD, GOOD | {"key": "other"}]}))
        self.assertTrue(self.errors(de={"merchants": [GOOD], "exclude": ["Q1"]}))
        self.assertTrue(self.errors(de='{"merchants": [{"key": "a", "key": "b"}]}'))

    def test_files_against_each_other(self):
        self.assertTrue(self.errors(de={"merchants": [GOOD]}, at={"merchants": [GOOD | {"key": "laden"}]}))
        self.assertTrue(self.errors(de={"merchants": [GOOD]}, at={"merchants": [GOOD | {"wikidata": ["Q2"]}]}))

    def test_file_names(self):
        self.assertTrue(self.errors(DE={"merchants": []}))
        self.assertTrue(self.errors(germany={"merchants": []}))

    def test_files_of_this_repository(self):
        self.assertEqual(validate.validate(sorted((ROOT / "overrides").glob("*")))[0], [])


if __name__ == "__main__":
    unittest.main()
