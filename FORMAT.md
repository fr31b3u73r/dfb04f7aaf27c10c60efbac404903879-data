# Data formats

All files are plain data. Everything is built monthly from OpenStreetMap and published as assets of the latest GitHub release.

Base address: `https://github.com/fr31b3u73r/dfb04f7aaf27c10c60efbac404903879-data/releases/latest/download/index.json`

## index.json

```json
{ "format": 1,
  "movedTo": null,
  "countries": {
    "DE": {
      "catalog": { "version": 2027010301, "sha256": "<hex>", "bytes": 21000, "url": "https://…/releases/download/<tag>/catalog-de.json" },
      "stores":  { "version": 2027010301, "sha256": "<hex>", "bytes": 1470000, "url": "https://…/stores-de.bin", "dataDate": "2026-12-28", "count": 97000 } } } }
```

- Country keys are upper case ISO 3166-1 alpha-2, file names lower case.
- `version` is an integer `yyyymmddNN` (build day plus a counter). It only grows, and only when the content of that file changed. The content comparison ignores the data date.
- `catalog` is always present. `stores` is missing when a country has no chain stores.
- `url` points to a tagged release, so an index never mixes two releases. All referenced assets are part of the same release, unchanged files are uploaded again.
- Clients load a file only if `version` is greater than the local one, and check `bytes` and `sha256` before use.
- `movedTo` is an optional https address of a new index.json.
- Clients ignore an index with an unknown `format`.

## catalog-xx.json

```json
{ "format": 1, "country": "DE", "merchants": [
  { "key": "rewe", "name": "REWE", "aliases": ["REWE Markt"], "category": "groceries", "wikidata": ["Q16968817"],
    "colorHex": "CC071E", "symbol": "basket", "popular": true, "stores": 3600 } ] }
```

| Field | Meaning |
|---|---|
| `key` | Stable. Curated slug (all keys of the first catalogue stay valid for ever), otherwise the Wikidata id |
| `name` | Display name |
| `aliases` | Other spellings, optional |
| `category` | groceries, drugstore, electronics, fashion, books, home, diy, sports, beauty, food, travel, leisure, online, multi |
| `kind` | merchant (default), prepaid, convertible, service |
| `wikidata` | Brand ids, empty or missing for brands without shops |
| `colorHex` | Six hex digits, optional. Clients derive a colour if missing |
| `symbol` | SF Symbol, optional. Clients derive it from the category |
| `redeemURL` | Provider's own page to check or exchange a voucher, optional |
| `matchesName` | false: `name` is an everyday word or very short, only aliases are searched in scanned text. Default true |
| `popular` | true for curated merchants, listed first. Default false |
| `stores` | Number of shops in this country, optional |

## stores-xx.bin

The whole file is compressed with raw DEFLATE. Little endian:

```
4s  "VBST"
u16 format version (1)
u16 reserved
u32 data date as yyyymmdd
u16 number of merchant keys M
u32 number of strings S
u32 number of stores N
M x (u8 length, UTF-8)    merchant keys, equal to `key` in the catalogue
S x (u16 length, UTF-8)   strings, index 0 is empty
N x i32 latitude * 1e6    column by column
N x i32 longitude * 1e6
N x u16 merchant index
N x u32 address (string index)
N x u32 opening_hours (string index)
```

## Rules of the build

- Places with their own ISO 3166-1 code (Hong Kong, Puerto Rico, Réunion) are countries of their own.
- Countries without any chain and without an override file are not in the index.
- A slug given in any override file is the key of that brand in every country. One brand never has two keys.
- `stores` is rounded to two significant digits, so small changes do not create a new version.
- `matchesName` is false for Latin names of up to 3 characters and for Chinese, Japanese and Korean names of up to 2.
- It is also false for chains without an override entry whose name is a frequent word in any language ("only", "kind").
- A chain that loses more than 20 % and at least 10 shops, or a country that loses more than 10 % and at least 20, keeps the country's previous files until a run accepts the loss.
- Every release also carries base-catalog.json.

## overrides/*.json (input, maintained by hand)

`overrides/_base.json` holds merchants for every country, `overrides/xx.json` those of one country. The country file wins field by field; merging is by `key`, then by any shared `wikidata` id.

```json
{ "merchants": [ { "key": "…", "wikidata": ["Q…"], "name": "…", "countries": ["DE", "AT"] } ],
  "exclude": ["Q…"] }
```

- Same fields as the catalogue except `stores` and `popular` (every entry in an override file is popular where it applies).
- With `wikidata`: the entry appears in every country where the brand has shops. `key` may be omitted, then the first Wikidata id is the key. An entry in `xx.json` whose brand has fewer than 3 shops in the data is still listed, as long as it has one.
- Without `wikidata` (online brands, multi-shop vouchers, prepaid cards): `key` is required. In `_base.json`, `countries` lists where it applies, missing means everywhere. In `xx.json` it applies to that country.
- `withoutShops: true`: a brand with `wikidata` that is listed even where it has no shops, because its vouchers are used online (Apple). Follows `countries` like a brand without ids.
- `exclude`: Wikidata ids that never appear in that country (or anywhere, in `_base.json`).

## base-catalog.json (built, bundled with the app)

A catalogue as above without `country` and `stores`, made from `_base.json` only. Entries carry `countries`: as curated, or for brands with shops the countries where the data has at least 3 of them; missing means everywhere; clients show and scan them only there, but always resolve their `key`.
