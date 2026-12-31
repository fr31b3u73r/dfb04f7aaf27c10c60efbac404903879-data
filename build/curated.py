"""Read and merge the hand-made files in overrides/. Standard library only."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OVERRIDES = ROOT / "overrides"
BASE = "_base.json"

FIELDS = ("key", "name", "aliases", "category", "kind", "wikidata", "colorHex", "symbol", "redeemURL",
          "matchesName", "countries", "withoutShops")
CATEGORIES = ("groceries", "drugstore", "electronics", "fashion", "books", "home", "diy", "sports", "beauty", "food",
              "travel", "leisure", "online", "multi")
KINDS = ("merchant", "prepaid", "convertible", "service")


def read(path):
    """(merchants, excluded ids) of one file, both empty when it does not exist."""
    path = Path(path)
    if not path.exists():
        return [], set()
    data = json.loads(path.read_text(encoding="utf-8"))
    merchants = [dict(m) for m in data.get("merchants", [])]
    for m in merchants:
        if "colorHex" in m:
            m["colorHex"] = m["colorHex"].upper()
    return merchants, set(data.get("exclude", []))


def key_of(merchant):
    return merchant.get("key") or merchant["wikidata"][0]


def merge(base, own):
    """Lay the entries of a country file over the base, field by field: match by key, then by a shared id."""
    merged = [dict(m) for m in base]
    by_key = {key_of(m): m for m in merged}
    by_id = {w: m for m in merged for w in m.get("wikidata", [])}
    for entry in own:
        ids = entry.get("wikidata", [])
        target = by_key.get(entry.get("key")) or next((by_id[w] for w in ids if w in by_id), None)
        if target is None and ids:
            target = by_key.get(ids[0])
        if target is None:
            merged.append(dict(entry))
            continue
        key = key_of(target)
        target.update(entry)
        # The key is stored in the vouchers of the app, so it never changes through a merge.
        target["key"] = key
        # The country file says that the entry applies here, whatever the base lists.
        target.pop("countries", None)
    return merged


def for_country(country, folder=OVERRIDES):
    """(merchants, excluded ids) that apply to one country."""
    base, base_exclude = read(Path(folder) / BASE)
    own, own_exclude = read(Path(folder) / f"{country.lower()}.json")
    return merge(base, own), base_exclude | own_exclude


def slugs(folder=OVERRIDES):
    """Wikidata id -> curated key, from all files. A chain described for one country has the same key in all others."""
    found = {}
    for path in sorted(Path(folder).glob("*.json")):
        for m in read(path)[0]:
            for w in m.get("wikidata", []):
                if "key" in m:
                    found.setdefault(w, m["key"])
    return found
