"""Chains of a country: names from the name-suggestion-index (NSI) and OpenStreetMap, corrected by overrides/."""
import collections
import functools
import json
import re
import unicodedata

from wordfreq import available_languages, zipf_frequency

import curated
from shoptypes import CATEGORY_OF, KEYS, allowed_types, types_of
from stores import dedupe, to_store

MIN_STORES = 3
MAX_ALIASES = 10
WIKIDATA = re.compile(r"Q[1-9][0-9]*")
NAME_TAGS = ("brand", "name", "short_name", "brand:en", "name:en", "alt_name", "official_name")

# Names that also appear in ordinary text of a voucher. Compared after fold().
EVERYDAY = set("""
action age alma amigo apollo apple arena art avia balance bank bar base basic basics best bella big bio bistro black blue
bonus book books boots bravo break bread burger cafe camera candy casa cash castle center central centre champion champs
change chat choice christ circle city class classic click club coach coast cocoa coffee color colors comfort compass
concept conrad continental cook cool coop corner cosmos country crown daily day delta denim depot diamond diesel digital
dino direct discount discovery dollar dream drive drogerie eat eco eden edge elan element elite energy epic esprit euro
europa event expert express extra factory family farm fashion fast feel festival film fire first fish fit five flash
fleet focus food forever forum fresh friends fun future galaxy galeria game gap garden general gift glamour global globus
gold golden good grand green group guess gulf happy harmony heart hello help hit holiday home hope hot house ideal idea
image inside intermarche joker joy jet kaufhaus key kids king kiosk kitchen lady land leader legend liberty life light
line lion local look lotus love lucky luna lush magic magnet mango market markt max maxi maximum media mega metro mini
minimarket mobil mobile mode modern moment moments monday monsoon moon more motel motion move movie music natura natural
nature new next nice night nord normal norma nova now number oasis ocean office offer one online open optic optical optik
option orange original outlet page palace panda paradise park party passion penny people pepper perfect pharmacy phone
pizza planet play plaza plus point polo post premier premium prestige price prima prime prisma pro profi pronto pull
pure quality quick rainbow red reno restaurant ritual rituals river roller rose royal sale sante saturn season second
select selection selecta service shell shoe shop shopping silver simple simply sky smart smile snack social sole solo
south spar special spirit sport sports spring star start station step stop store studio style subway success summer sun
sunny super supermarket supreme sushi swiss system target tea team tech tempo terra time tip today top total touch town
toy toys trade travel trend trio tui ultra union unique united unity universal uno urban value via victoria victory vip
vision vital vitamin viva wave way west white wind wine winner wish women world yes young your zone
bazar blanco bonjour bueno carta casino centro ciudad cinema cine corte credito dia dias familia fiesta fresco grande
gratis libro linea madre mercado mundo norte nuevo oferta padre paris precio primo punto regalo sol tienda tiempo valor
verde vida bon cadeau carte chez coeur ecole etoile fleur jour jardin maison marche monde nouveau parfum petit plaisir
soleil temps vie bauer becker danke fischer frisch garten geschenk gut gutschein haus kaufland kunde laden leben mueller
muller neu nordsee richter sommer stern tag welt wert winter zeit dom dobry nowy sklep zabka swiat maxima monopol
""".split())


def fold(text):
    """For comparing: without case, accents, spaces and punctuation."""
    text = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in text if c.isalnum())


def is_risky(name):
    """Too short or too ordinary to be looked up in scanned text."""
    signs = [c for c in unicodedata.normalize("NFC", name) if c.isalnum()]
    # A Chinese, Japanese or Korean sign says more than a letter, so three of them are long enough.
    short = 2 if any(unicodedata.east_asian_width(c) in "WF" for c in signs) else 3
    return len(signs) <= short or fold(name) in EVERYDAY or fold(name).isdigit()


# Their word lists need a separate splitter, and is_risky() covers them.
WITHOUT_SPACES = {"zh", "ja", "ko"}
LANGUAGES = [code for code in available_languages() if code not in WITHOUT_SPACES]
FREQUENT = 3.5


@functools.cache
def is_frequent_word(name):
    """At least about 3 times in a million words of any language, like "only" or "kind".

    Well-known brands are frequent as well, so this is only for chains nobody has looked at.
    """
    return name.isalpha() and any(zipf_frequency(name, code) >= FREQUENT for code in LANGUAGES)


class Brands:
    """The NSI entries with a Wikidata id, for the types we know."""

    def __init__(self, path):
        with open(path, encoding="utf-8") as f:
            tree = json.load(f)["nsi"]
        self.items = collections.defaultdict(list)
        for key in KEYS:
            for path, group in tree.items():
                if not path.startswith(f"brands/{key}/"):
                    continue
                kind = f"{key}={path.split('/')[2]}"
                for item in group["items"] if kind in CATEGORY_OF else ():
                    if wikidata := item["tags"].get("brand:wikidata"):
                        self.items[wikidata].append((kind, item))

    def types(self, ids):
        return {kind for w in ids for kind, _ in self.items.get(w, ())}

    def names(self, ids):
        """All spellings, main names first."""
        found = [item["tags"].get(tag) for tag in NAME_TAGS for w in ids for _, item in self.items.get(w, ())]
        found += [item["displayName"] for w in ids for _, item in self.items.get(w, ())
                  if "(" not in item["displayName"]]
        return [n for n in dict.fromkeys(found) if n]

    def names_in(self, ids, regions):
        """Spellings of the entries that NSI lists for this country."""
        items = [item for w in ids for _, item in self.items.get(w, ())
                 if regions & {str(x).lower() for x in item["locationSet"].get("include", ["001"])}]
        found = [item["tags"].get(tag) for tag in NAME_TAGS for item in items]
            # matchNames are lower case and loose. A single word such as "wünsche" would match ordinary text.
        found += [n for item in items for n in item.get("matchNames", []) if " " in n]
        return [n for n in dict.fromkeys(found) if n]


def tidy(text):
    return " ".join(text.split())


def votes_for_name(shops, listed):
    """How often each spelling is used. The name of a single shop only counts for brands that NSI knows."""
    votes = collections.Counter()
    for s in shops:
        name = s["tags"].get("brand") or (s["tags"].get("name") if listed else None)
        if name and ";" not in name and len(name) <= 60 and fold(name):
            votes[tidy(name)] += 1
    return votes


def choose_name(votes, known, taken=()):
    """The most frequent name in the country, in the spelling of NSI if it has one. None without any name.

    Shops of a side brand often carry the name of the main brand. If that belongs to a bigger chain already, the
    next name is used, if there is one ("EDEKA Getränkemarkt" instead of a second "EDEKA").
    """
    groups = collections.defaultdict(collections.Counter)
    for name, n in votes.items():
        groups[fold(name)][name] += n
    order = sorted(groups, key=lambda g: (-sum(groups[g].values()), g))
    order += [fold(n) for n in known if fold(n) not in groups]
    if not order:
        return None
    best = next((g for g in order if g not in taken), order[0])
    spellings = [n for n in known if fold(n) == best] or sorted(groups[best])
    return max(spellings, key=lambda n: groups[best][n])


def choose_aliases(name, votes, known, taken):
    """Other spellings worth searching for, without those that are the name of another chain."""
    enough = max(MIN_STORES, sum(votes.values()) * 0.03)
    observed = [n for n, count in sorted(votes.items(), key=lambda v: (-v[1], v[0])) if count >= enough]
    result, seen = [], {fold(name)} | taken
    for alias in map(tidy, observed + known):
        if fold(alias) and fold(alias) not in seen and not is_risky(alias) and len(alias) <= 60:
            seen.add(fold(alias))
            result.append(alias)
    return result[:MAX_ALIASES]


def choose_category(shops, listed):
    """Category of the type under which the chain is mapped most often here. Types that NSI lists come first."""
    counts = collections.Counter(t for s in shops for t in types_of(s["tags"]))
    counts = {t: n for t, n in counts.items() if t in listed} or counts
    return CATEGORY_OF[min(counts, key=lambda t: (-counts[t], t))]


def rounded(n):
    """Two significant digits, so that a few new shops do not change the catalogue."""
    return int(float(f"{n:.1e}"))


def entry(merchant, popular, stores=None):
    """A catalogue entry in a fixed order of fields. Default values are left out."""
    result = {"key": curated.key_of(merchant), "name": merchant["name"]}
    if merchant.get("aliases"):
        result["aliases"] = merchant["aliases"]
    result["category"] = merchant["category"]
    if merchant.get("kind", "merchant") != "merchant":
        result["kind"] = merchant["kind"]
    for field in ("wikidata", "colorHex", "symbol", "redeemURL"):
        if merchant.get(field):
            result[field] = merchant[field]
    if merchant.get("matchesName") is False:
        result["matchesName"] = False
    if popular:
        result["popular"] = True
    if merchant.get("countries"):
        result["countries"] = merchant["countries"]
    if stores:
        result["stores"] = rounded(stores)
    return result


def dump(catalog):
    return (json.dumps(catalog, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def base_catalog(counts, folder=curated.OVERRIDES):
    """(catalogue from _base.json, brands without any data). `counts`: country -> key -> number of shops.

    A brand with shops is only offered where the data has them, unless `countries` is set by hand.
    """
    entries, unknown = [], []
    for m in curated.read(folder / curated.BASE)[0]:
        if m.get("wikidata") and not m.get("withoutShops") and not m.get("countries"):
            found = {c: n[curated.key_of(m)] for c, n in counts.items() if n.get(curated.key_of(m))}
            enough = [c for c, n in found.items() if n >= MIN_STORES] or list(found)
            if enough:
                m = m | {"countries": sorted(enough)}
            else:
                unknown.append(curated.key_of(m))
        entries.append(entry(m, True))
    return {"format": 1, "merchants": entries}, unknown


def group_by_chain(shops, by_id, excluded, brands, slugs):
    """Shops per key. A curated chain comes first, then a brand that NSI knows, then the first id of the shop."""
    groups = collections.defaultdict(list)
    for s in shops:
        ids = [w.strip() for w in s["tags"].get("brand:wikidata", "").split(";")]
        ids = [w for w in ids if WIKIDATA.fullmatch(w) and w not in excluded]
        chosen = next((w for w in ids if w in by_id), None) or next((w for w in ids if w in brands.items), None)
        chosen = chosen or next(iter(ids), None)
        if chosen and types_of(s["tags"]):
            groups[curated.key_of(by_id[chosen]) if chosen in by_id else slugs.get(chosen, chosen)].append((chosen, s))
    return groups


def build(country, shops, brands, regions, folder=curated.OVERRIDES):
    """(catalogue, stores per key, notes) of one country."""
    merchants, excluded = curated.for_country(country, folder)
    merchants = [m for m in merchants if not excluded & set(m.get("wikidata", []))]
    by_id = {w: m for m in merchants for w in m.get("wikidata", [])}
    by_key = {curated.key_of(m): m for m in merchants}
    expected = {curated.key_of(m) for m in curated.read(folder / f"{country.lower()}.json")[0]}
    chains, stores, votes, spellings, notes = {}, {}, {}, {}, []

    for key, found in sorted(group_by_chain(shops, by_id, excluded, brands, curated.slugs(folder)).items()):
        own = by_key.get(key)
        ids = own["wikidata"] if own and own.get("wikidata") else sorted({w for w, _ in found})
        group = [s for _, s in found]
        listed = brands.types(ids)
        chain = {"key": key, "wikidata": ids} | (own or {})
        chain["category"] = chain.get("category") or choose_category(group, listed)
        allowed = allowed_types(key, chain["category"], listed)
        kept = dedupe([to_store(s) for s in group if allowed.intersection(types_of(s["tags"]))])
        if len(kept) < (1 if own else MIN_STORES):
            continue
        votes[key] = votes_for_name(group, bool(listed))
        chains[key], stores[key], spellings[key] = chain, kept, brands.names(ids)

    taken = {fold(m["name"]) for m in chains.values() if "name" in m}
    for key in sorted(chains, key=lambda k: (-len(stores[k]), k)):
        chain = chains[key]
        if "name" in chain:
            continue
        name = choose_name(votes[key], spellings[key], taken)
        if not name:
            del chains[key], stores[key]
            continue
        chain["name"] = name
        taken.add(fold(name))
        if is_risky(name) or (WIKIDATA.fullmatch(key) and is_frequent_word(name)):
            chain.setdefault("matchesName", False)

    own_names = {fold(m["name"]): key for key, m in by_key.items() if "name" in m}
    for key, chain in chains.items():
        if key not in by_key:
            if twin := own_names.get(fold(chain["name"])):
                notes.append(f"{country}: {chain['name']} is listed twice, as {twin} by hand and as {key} from the data")
            known = brands.names_in(chain["wikidata"], regions)
            chain["aliases"] = choose_aliases(chain["name"], votes[key], known, taken)

    result = []
    for key, m in by_key.items():
        applies = country in m.get("countries", [country])
        if key in chains:
            result.append((0 if applies else 1, chains[key]))
        elif m.get("wikidata") and not m.get("withoutShops"):
            if key in expected:
                notes.append(f"{country}: {key} ({m.get('name', '?')}) has no shops in the data, not listed")
        elif applies:
            result.append((0, m))
    result += [(1, c) for key, c in chains.items() if key not in by_key]
    result.sort(key=lambda r: (r[0], -rounded(len(stores.get(curated.key_of(r[1]), ()))), curated.key_of(r[1])))
    entries = [entry({k: v for k, v in m.items() if k != "countries"}, rank == 0, len(stores.get(curated.key_of(m), ())))
               for rank, m in result]
    return {"format": 1, "country": country, "merchants": entries}, stores, notes
