"""Brings catalog.tsv up to date with the packs of a new edition. The plugin
reads it to find out what it can download.

Usage: catalog.py TAG PACK.tar...

Each line gives a file's name, the release it is in, its size, the day its
charts begin, and the area it covers: south, west, north and east.
"""

import pathlib
import sys
import tarfile

CATALOG = pathlib.Path(__file__).resolve().parent.parent / "catalog.tsv"


def described(path, tag):
    with tarfile.open(path) as tar:
        rows = [line.split("\t") for line in tar.extractfile("index.tsv").read().decode().splitlines()]
    pack = rows[0]
    if pack[2] == "sectional":
        area = [float(value) for value in rows[1][1:5]]
    else:
        # The middles of the approach plates, and a little more.
        places = [(float(row[10]), float(row[11])) for row in rows if row[0] == "chart" and len(row) > 11]
        if not places:
            return None
        south, north = min(lat for lat, _ in places), max(lat for lat, _ in places)
        west, east = min(lon for _, lon in places), max(lon for _, lon in places)
        area = [south - 0.2, west - 0.2, north + 0.2, east + 0.2]
    return ["file", path.name, tag, str(path.stat().st_size), pack[5], *(f"{value:.3f}" for value in area)]


def main():
    tag, paths = sys.argv[1], [pathlib.Path(name) for name in sys.argv[2:]]
    new = [row for row in (described(path, tag) for path in paths) if row]
    kinds = {row[1].split("-")[0] for row in new}
    old = [line.split("\t") for line in CATALOG.read_text().splitlines()[1:]] if CATALOG.exists() else []
    rows = sorted([row for row in old if row[1].split("-")[0] not in kinds] + new, key=lambda row: row[1])
    CATALOG.write_text("catalog\t1\n" + "".join("\t".join(row) + "\n" for row in rows))
    print(f"{len(new)} new files, {len(rows)} in all")


if __name__ == "__main__":
    main()
