import datetime
import json
import os
import unittest
from unittest import mock

from helpers import Folder

import check
import index
import release
import stores

DAY = datetime.date(2027, 1, 3)
ADDRESS = "https://github.com/o/r/releases/download/data-2027010301"


def store(number):
    return {"type": "n", "id": number, "lat": 50 + number / 100, "lon": 10.0, "address": "", "hours": ""}


class RunTest(unittest.TestCase):
    """Two monthly runs after each other, without GitHub."""

    def setUp(self):
        self.folder = Folder(self)
        self.previous, self.counts = self.folder.make("previous"), self.folder.make("counts")
        self.overrides = self.folder.make("overrides")
        self.runs = 0

    def run_month(self, shops, day=DAY, date="2026-12-28", **options):
        """`shops`: country -> chain -> number of shops. Returns index and messages."""
        self.runs += 1
        dist, new = self.folder.make(f"dist{self.runs}"), self.folder.make(f"new{self.runs}")
        for country, chains in shops.items():
            code = country.lower()
            (dist / f"catalog-{code}.json").write_text(json.dumps({"country": country, "merchants": sorted(chains)}))
            if chains:
                (dist / f"stores-{code}.bin").write_bytes(
                    stores.encode(date, {k: [store(i) for i in range(n)] for k, n in chains.items()}))
            (new / f"{code}.json").write_text(json.dumps(chains))
        messages = check.check(dist, new, self.previous, self.counts, overrides=self.overrides, **options)
        result = index.write(dist, self.previous, ADDRESS, day)
        self.previous = dist
        return result["countries"], messages

    def test_first_run(self):
        countries, messages = self.run_month({"DE": {"a": 5}, "AQ": {}})
        self.assertEqual(messages, [])
        self.assertEqual(countries["DE"]["stores"]["version"], 2027010301)
        self.assertEqual(countries["DE"]["stores"]["dataDate"], "2026-12-28")
        self.assertEqual(countries["DE"]["stores"]["count"], 5)
        self.assertEqual(countries["DE"]["catalog"]["url"], f"{ADDRESS}/catalog-de.json")
        self.assertNotIn("stores", countries["AQ"])

    def test_version_grows_only_with_the_content(self):
        first, _ = self.run_month({"DE": {"a": 5}, "AT": {"a": 5}})
        later = datetime.date(2027, 2, 3)
        second, _ = self.run_month({"DE": {"a": 5}, "AT": {"a": 6}}, later, "2027-01-28")
        self.assertEqual(second["DE"], first["DE"])
        self.assertEqual(second["AT"]["catalog"], first["AT"]["catalog"])
        self.assertEqual(second["AT"]["stores"]["version"], 2027020301)
        third, _ = self.run_month({"DE": {"a": 5}, "AT": {"a": 7}}, later)
        self.assertEqual(third["AT"]["stores"]["version"], 2027020302)
        self.assertGreater(index.next_version(datetime.date(2026, 1, 1), 2027020302), 2027020302)

    def test_loss_keeps_the_previous_files(self):
        first, _ = self.run_month({"DE": {"a": 100, "b": 500}, "AT": {"a": 100}})
        files = {p.name: p.read_bytes() for p in self.previous.glob("*-de.*")}
        second, messages = self.run_month({"DE": {"a": 70, "b": 500}, "AT": {"a": 95}}, datetime.date(2027, 2, 3))
        self.assertEqual(len(messages), 1)
        self.assertIn("a 100 -> 70", messages[0])
        self.assertEqual(second["DE"], first["DE"])
        self.assertEqual({p.name: p.read_bytes() for p in self.previous.glob("*-de.*")}, files)
        self.assertEqual(json.loads((self.counts / "de.json").read_text())["a"], 100)
        self.assertEqual(json.loads((self.counts / "at.json").read_text())["a"], 95)
        third, messages = self.run_month({"DE": {"a": 70, "b": 500}, "AT": {"a": 95}}, accept=["DE"])
        self.assertEqual((messages, third["DE"]["stores"]["count"]), ([], 570))

    def test_country_that_vanished_is_kept(self):
        self.run_month({"DE": {"a": 100}, "AT": {"a": 100}})
        countries, messages = self.run_month({"DE": {"a": 100}})
        self.assertEqual(countries["AT"]["stores"]["count"], 100)
        self.assertEqual(len(messages), 1)

    def test_limited_run_keeps_all_others(self):
        self.run_month({"DE": {"a": 100}, "AT": {"a": 100}})
        countries, messages = self.run_month({"DE": {"a": 101}}, only=["DE"])
        self.assertEqual([countries[c]["stores"]["count"] for c in ("DE", "AT")], [101, 100])
        self.assertEqual(messages, [])

    def test_limits(self):
        self.assertEqual(check.problems({"a": 3}, {"a": 2}), [])
        self.assertEqual(check.problems({"a": 45}, {"a": 36}), [])
        self.assertEqual(check.problems({"a": 100, "b": 900}, {"a": 80, "b": 900}), [])
        self.assertEqual(len(check.problems({"a": 100, "b": 900}, {"a": 79, "b": 900})), 1)
        self.assertEqual(len(check.problems({str(i): 50 for i in range(20)}, {str(i): 44 for i in range(20)})), 1)
        self.assertEqual(check.problems({"a": 100}, {}, {"a"}), [])

    def test_chain_that_got_a_curated_key_is_no_loss(self):
        (self.overrides / "de.json").write_text(json.dumps({"merchants": [{"key": "big", "wikidata": ["Q2"]}],
                                                            "exclude": ["Q3"]}))
        self.assertEqual(check.replaced_keys({"Q1": 9, "Q2": 9, "Q3": 9, "big": 9}, "DE", self.overrides), {"Q2", "Q3"})

    def test_damaged_previous_file_stops_the_run(self):
        self.run_month({"DE": {"a": 5}})
        (self.previous / "catalog-de.json").write_text("{}")
        with self.assertRaises(SystemExit):
            self.run_month({"DE": {"a": 5}})


class FakeHub:
    """Answers the gh calls of release.py from memory. Like GitHub it allows several drafts with one tag."""

    def __init__(self):
        self.releases, self.refuse, self.damage, self.late = [], 0, False, 0

    def add(self, tag, draft=False, author=release.AUTHOR):
        self.releases.append({"id": len(self.releases) + 1, "tag_name": tag, "draft": draft, "author": {"login": author}, "files": {}})

    def tags(self, draft=False):
        return sorted(r["tag_name"] for r in self.releases if r["draft"] == draft)

    def one(self, tag):
        found = [r for r in self.releases if r["tag_name"] == tag]
        assert len(found) == 1, f"{len(found)} releases for {tag}"
        return found[0]

    def __call__(self, *args):
        args = [str(a) for a in args]
        if args[0] == "api":
            if "DELETE" in args:
                self.releases = [r for r in self.releases if r["id"] != int(args[-1].rsplit("/", 1)[1])]
                return ""
            return json.dumps([[{k: v for k, v in r.items() if k != "files"} for r in self.releases]])
        action, tag = args[1:3]
        if action == "create":
            assert "--draft" in args
            self.add(tag, draft=True)
        elif action == "upload":
            if self.refuse:
                self.refuse -= 1
                raise RuntimeError("secondary rate limit")
            for path in args[3:-1]:
                with open(path, "rb") as f:
                    self.one(tag)["files"][os.path.basename(path)] = f.read()
        elif action == "download":
            files = list(self.one(tag)["files"].items())
            if self.late:
                self.late -= 1
                files = files[:-7]
            for name, data in files:
                with open(os.path.join(args[4], name), "wb") as f:
                    f.write(data[1:] if self.damage else data)
        elif action == "edit":
            self.one(tag)["draft"] = False
        elif action == "delete":
            assert not self.one(tag)["draft"]
            self.releases.remove(self.one(tag))
        return ""


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.folder, self.hub = Folder(self), FakeHub()
        for patch in (mock.patch.object(release, "gh", self.hub), mock.patch("time.sleep"), mock.patch("builtins.print"),
                      mock.patch.dict(os.environ, {"GITHUB_REPOSITORY": "o/r", "GITHUB_SHA": "0"})):
            patch.start()
            self.addCleanup(patch.stop)
        self.dist = self.folder.make("dist")
        for i in range(60):
            (self.dist / f"file-{i}").write_text(str(i) * 3)
        (self.dist / "index.json").write_text('{"countries": {}}')

    def test_publish_after_refused_uploads(self):
        self.hub.refuse = 3
        release.publish(self.dist, "data-2027010301")
        self.assertFalse(self.hub.one("data-2027010301")["draft"])
        self.assertEqual(len(self.hub.one("data-2027010301")["files"]), 61)

    def test_files_that_are_listed_late(self):
        for late in (1, release.CHECKS - 1):
            self.hub.releases, self.hub.late = [], late
            release.publish(self.dist, "data-2027010301")
            self.assertFalse(self.hub.one("data-2027010301")["draft"])

    def test_missing_files_are_named(self):
        self.hub.late = 99
        with self.assertRaisesRegex(SystemExit, "7 of 61 files: .*missing"):
            release.publish(self.dist, "data-2027010301")
        self.assertTrue(self.hub.one("data-2027010301")["draft"])

    def test_damaged_draft_stays_a_draft(self):
        self.hub.damage = True
        with self.assertRaises(SystemExit):
            release.publish(self.dist, "data-2027010301")
        self.assertTrue(self.hub.one("data-2027010301")["draft"])

    def test_clean_touches_only_own_releases(self):
        for month in range(1, 6):
            self.hub.add(f"data-20270{month}0301")
        self.hub.add("data-2027050302", draft=True)
        self.hub.add("v1.0")
        self.hub.add("data-2020010101", author="somebody")
        self.hub.add("data-2027050301", draft=True)
        release.clean()
        self.assertEqual(self.hub.tags(draft=True), [])
        self.assertEqual(self.hub.tags(), ["data-2020010101", "data-2027030301", "data-2027040301", "data-2027050301", "v1.0"])

    def test_failed_run_can_be_repeated(self):
        self.hub.damage = True
        with self.assertRaises(SystemExit):
            release.publish(self.dist, "data-2027010301")
        self.hub.damage = False
        release.publish(self.dist, "data-2027010301")
        release.publish(self.dist, "data-2027010301")
        release.clean()
        self.assertEqual((self.hub.tags(), self.hub.tags(draft=True)), (["data-2027010301"], []))
        (self.dist / "file-1").write_text("other")
        with self.assertRaises(SystemExit):
            release.publish(self.dist, "data-2027010301")

    def test_first_run_has_no_previous(self):
        self.hub.add("data-2027010301", draft=True)
        release.previous(self.folder.path / "previous")
        self.assertEqual(list((self.folder.path / "previous").iterdir()), [])

    def test_next_tag(self):
        self.assertEqual(release.next_tag({"data-2027010301"}, DAY), "data-2027010302")


if __name__ == "__main__":
    unittest.main()
