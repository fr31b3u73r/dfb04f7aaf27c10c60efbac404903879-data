"""The two small source files next to OpenStreetMap, pinned by version and checksum."""
import hashlib
import sys
import urllib.request
from pathlib import Path

SOURCES = {
    "nsi.json": ("https://cdn.jsdelivr.net/npm/name-suggestion-index@9.0.20261121/dist/json/nsi.json",
                 "1cef28c58f5e89bbbf23c2723c1c73d75b75eec571af8ce5b1f7623c60d98e11"),
    "borders.json": ("https://raw.githubusercontent.com/rapideditor/country-coder/v6.0.0/src/data/borders.json",
                     "1b7bcaec215f7a7df5404d633f193cf069befbf55316deeae2e1178a96a6db3c"),
}
FOLDER = Path(__file__).resolve().parents[1] / "cache"


def fetch(folder=FOLDER):
    """Paths of nsi.json and borders.json. Downloads what is missing."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name, (url, checksum) in SOURCES.items():
        path = folder / name
        if not path.exists():
            request = urllib.request.Request(url, headers={"User-Agent": "osm-brand-directory/1.0"})
            with urllib.request.urlopen(request, timeout=120) as r:
                data = r.read()
            if hashlib.sha256(data).hexdigest() != checksum:
                raise ValueError(f"{url} does not have the expected checksum")
            path.write_bytes(data)
        elif hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
            raise ValueError(f"{path} does not have the expected checksum, delete it and try again")
    return folder / "nsi.json", folder / "borders.json"


if __name__ == "__main__":
    print(*fetch(sys.argv[1] if len(sys.argv) > 1 else FOLDER))
