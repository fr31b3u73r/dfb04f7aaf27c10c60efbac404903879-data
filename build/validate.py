#!/usr/bin/env python3
"""Check the files in overrides/. Standard library only.

    python3 build/validate.py                 all files, also against each other
    python3 build/validate.py overrides/de.json   only these files

Errors end with exit code 1. Warnings do not.
"""
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import curated  # noqa: E402

WIKIDATA = re.compile(r"Q[1-9][0-9]*")
SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
COLOR = re.compile(r"[0-9A-Fa-f]{6}")
SYMBOL = re.compile(r"[a-z0-9]+(\.[a-z0-9]+)*")
# ISO 3166-1 alpha-2, plus XK, which Apple and OpenStreetMap use for Kosovo.
COUNTRIES = set("""
AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ CA CC CD
CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF
GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN
KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA
NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI
SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI
VN VU WF WS YE YT ZA ZM ZW XK""".split())


class DuplicateField(ValueError):
    pass


def no_duplicate_fields(pairs):
    names = [name for name, _ in pairs]
    double = {name for name in names if names.count(name) > 1}
    if double:
        raise DuplicateField(f"field {', '.join(sorted(double))} appears twice in one object near {str(pairs)[:120]}")
    return dict(pairs)


def is_text(value):
    return isinstance(value, str) and value and value == value.strip() and "\n" not in value


def text_list(value, field, error, pattern=None, hint="text without surrounding spaces"):
    """The usable values of a list field. Complains about everything else."""
    if not isinstance(value, list) or not value:
        error(f"{field} must be a list with at least one value, leave the field out otherwise")
        return []
    good = []
    for item in value:
        if not is_text(item) or (pattern and not pattern.fullmatch(item)):
            error(f"{field}: {item!r} is not valid, expected {hint}")
        elif item in good:
            error(f"{field}: {item!r} is listed twice")
        else:
            good.append(item)
    return good


def check_merchant(m, is_base, base_keys, base_ids, error, warn):
    for field in m:
        if field not in curated.FIELDS:
            error(f"unknown field {field!r}, allowed: {', '.join(curated.FIELDS)}")
    ids = text_list(m["wikidata"], "wikidata", error, WIKIDATA, "an id like Q12345") if "wikidata" in m else []
    key = m.get("key")
    if "key" in m and not is_text(key):
        error("key must be a text without spaces around it")
        key = None
    elif key is None:
        if not ids:
            error("needs a key, because it has no wikidata id")
    elif not (SLUG.fullmatch(key) or WIKIDATA.fullmatch(key)):
        error(f"key {key!r} is not valid, expected lower case letters, digits, - or _ (or a Wikidata id)")
    elif WIKIDATA.fullmatch(key) and key not in ids:
        error(f"key {key} is a Wikidata id that is missing in wikidata")

    known = key in base_keys or any(w in base_ids for w in ids)
    for field in ("name", "category"):
        if field in m:
            continue
        if is_base:
            error(f"needs {field}, because base-catalog.json is made from this file alone")
        elif not ids and base_keys and not known:
            error(f"needs {field}, because it has no wikidata id and key {key!r} is not in {curated.BASE}")
        elif not ids and not base_keys:
            warn(f"has no {field}, which is only right if key {key!r} is in {curated.BASE}")
    if "name" in m and not is_text(m["name"]):
        error(f"name {m['name']!r} is empty or has spaces around it")
    aliases = text_list(m["aliases"], "aliases", error) if "aliases" in m else []
    if m.get("name") in aliases:
        error("aliases repeats the name")
    if "category" in m and m["category"] not in curated.CATEGORIES:
        error(f"category {m['category']!r} is unknown, allowed: {', '.join(curated.CATEGORIES)}")
    if "kind" in m and m["kind"] not in curated.KINDS:
        error(f"kind {m['kind']!r} is unknown, allowed: {', '.join(curated.KINDS)}")
    if "colorHex" in m and not (is_text(m["colorHex"]) and COLOR.fullmatch(m["colorHex"])):
        error(f"colorHex {m['colorHex']!r} is not valid, expected six hex digits without #")
    if "symbol" in m and not (is_text(m["symbol"]) and SYMBOL.fullmatch(m["symbol"])):
        error(f"symbol {m['symbol']!r} does not look like an SF Symbol name")
    if "matchesName" in m and not isinstance(m["matchesName"], bool):
        error("matchesName must be true or false")
    if "withoutShops" in m:
        if m["withoutShops"] is not True:
            error("withoutShops can only be true, leave it out otherwise")
        elif not ids and not known:
            error("withoutShops is only for brands with a wikidata id, all others are listed without shops anyway")
    if m.get("matchesName") is False and not m.get("aliases") and is_base:
        warn("matchesName is false and there are no aliases, so scanned text never finds it")
    if "redeemURL" in m:
        try:
            url = urlsplit(m["redeemURL"])
            good = url.scheme == "https" and "." in (url.hostname or "") and not url.username and is_text(m["redeemURL"])
        except (ValueError, AttributeError, TypeError):
            good = False
        if not good or " " in m["redeemURL"]:
            error(f"redeemURL {m['redeemURL']!r} is not a complete https address")
    if "countries" in m:
        if not is_base:
            error(f"countries is only allowed in {curated.BASE}, this file already stands for one country")
        else:
            for c in text_list(m["countries"], "countries", error):
                if c not in COUNTRIES:
                    error(f"countries: {c!r} is not an ISO country code in upper case")


def check_file(path, base, errors, warnings):
    """Returns the content, or None when the file cannot be read."""
    def error(text):
        errors.append(f"{path}: {text}")

    is_base = path.name == curated.BASE
    if not is_base and not (path.suffix == ".json" and path.stem == path.stem.lower()
                            and path.stem.upper() in COUNTRIES):
        error(f"file name must be {curated.BASE} or a country code in lower case like de.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=no_duplicate_fields)
    except (OSError, ValueError) as problem:
        return error(f"cannot be read: {problem}")
    if not isinstance(data, dict) or not isinstance(data.get("merchants", []), list):
        return error('must be an object like {"merchants": [...], "exclude": [...]}')
    for field in data:
        if field not in ("merchants", "exclude"):
            error(f"unknown field {field!r}, allowed: merchants, exclude")

    base_keys = {m["key"] for m in base if "key" in m}
    base_ids = {w for m in base for w in m.get("wikidata", [])}
    before, seen_keys, seen_ids = len(errors), {}, {}
    for number, m in enumerate(data.get("merchants", [])):
        if not isinstance(m, dict):
            error(f"merchants[{number}] must be an object")
            continue
        ids = m.get("wikidata") if isinstance(m.get("wikidata"), list) else []
        label = f"merchants[{number}] ({m.get('key') or m.get('name') or next(iter(ids), '?')})"
        check_merchant(m, is_base, base_keys, base_ids, lambda t: error(f"{label}: {t}"),
                       lambda t: warnings.append(f"{path}: {label}: {t}"))
        key = m.get("key") or next(iter(ids), None)
        for value, seen, what in [(key, seen_keys, "key")] + [(w, seen_ids, "wikidata id") for w in dict.fromkeys(map(str, ids))]:
            if value is not None and str(value) in seen:
                error(f"{label}: {what} {value} is already used by {seen[str(value)]}")
            else:
                seen[str(value)] = label
    if "exclude" in data and data["exclude"] != []:
        for w in text_list(data["exclude"], "exclude", error, WIKIDATA, "an id like Q12345"):
            if w in seen_ids:
                error(f"exclude: {w} is also listed as {seen_ids[w]}")
    return data if len(errors) == before else None


def check_together(files, base, errors):
    """One brand has one key and one key means one brand in all countries, because the key is stored in vouchers."""
    key_of_id, ids_of_key = {}, {}
    for m in base:
        for w in m.get("wikidata", []):
            key_of_id[w] = (curated.key_of(m), curated.BASE)
        ids_of_key[curated.key_of(m)] = (set(m.get("wikidata", [])), curated.BASE)
    for path, data in files.items():
        if path.name == curated.BASE:
            continue
        claimed = {}
        for m in curated.merge(base, data.get("merchants", [])):
            key, ids = curated.key_of(m), set(m.get("wikidata", []))
            for w in ids:
                if claimed.setdefault(w, key) != key:
                    errors.append(f"{path}: {w} belongs to both {claimed[w]} and {key} after merging with {curated.BASE}")
                other, where = key_of_id.setdefault(w, (key, path.name))
                if other != key and where != curated.BASE:
                    errors.append(f"{path}: {w} has the key {key} here, but {other} in {where}")
            others, where = ids_of_key.setdefault(key, (ids, path.name))
            if ids and others and not ids & others:
                errors.append(f"{path}: key {key} stands for {', '.join(sorted(ids))} here, but for "
                              f"{', '.join(sorted(others))} in {where}. Different brands need different keys")


def validate(paths):
    """(errors, warnings) as lists of messages."""
    errors, warnings, files = [], [], {}
    folders = {p.parent for p in paths}
    base = []
    for folder in folders:
        try:
            base = curated.read(folder / curated.BASE)[0]
            curated.merge(base, [])
        except (ValueError, KeyError, TypeError, AttributeError, IndexError):
            base = []  # Reported when that file itself is checked.
    for path in paths:
        data = check_file(path, base, errors, warnings)
        if data is not None:
            files[path] = data
    check_together(files, base, errors)
    return errors, warnings


def main():
    if any(a.startswith("-") for a in sys.argv[1:]):
        sys.exit(__doc__)
    paths = [Path(a) for a in sys.argv[1:]] or sorted(curated.OVERRIDES.glob("*"))
    errors, warnings = validate(paths)
    for text in warnings:
        print("warning:", text)
    for text in errors:
        print("ERROR:", text)
    print(f"{len(paths)} files, {len(errors)} errors, {len(warnings)} warnings")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
