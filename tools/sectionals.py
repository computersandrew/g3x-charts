"""Makes a pack of map tiles from each FAA sectional chart.

The tiles are 512 pixels square and follow the usual web map scheme: at zoom z
the world is 2^z tiles across in the Mercator projection. The chart's borders
and legend are cut off; pixels outside the chart are clear.

Usage: sectionals.py --out FOLDER CHART.zip...
"""

import argparse
import datetime
import io
import math
import pathlib
import re
import zipfile

import numpy
import rasterio
import rasterio.io
import rasterio.transform
import rasterio.warp
from PIL import Image

import packs

ZOOMS = (10, 9, 8, 7)  # the first keeps nearly all the detail of the paper chart
TILE = 512
WORLD = 2.0 * math.pi * 6378137.0
MERCATOR = "EPSG:3857"
# The same, counted from the middle of the Pacific for a chart across the 180th meridian.
PACIFIC = "+proj=merc +a=6378137 +b=6378137 +lat_ts=0 +lon_0=180 +x_0=0 +y_0=0 +k=1 +units=m +nadgrids=@null +no_defs"
# These lie at an angle or in a corner of a white sheet.
LOOSE = ("Hawaiian Islands", "Mariana Islands Inset", "Samoan Islands Inset")
SKIPPED = ("Honolulu Inset",)  # an enlarged part of the Hawaiian Islands


def expanded(source):
    """The chart in color; the FAA's files hold palette numbers."""
    band = source.read(1)
    palette = numpy.zeros((256, 3), numpy.uint8)
    for index, color in source.colormap(1).items():
        palette[index] = color[:3]
    return numpy.moveaxis(palette[band], -1, 0)


def longest(inside, gap):
    """The longest stretch that is true, ignoring interruptions up to gap."""
    places = numpy.flatnonzero(inside)
    if len(places) == 0:
        return None
    breaks = numpy.flatnonzero(numpy.diff(places) > gap)
    starts = [places[0], *places[breaks + 1]]
    ends = [*places[breaks], places[-1]]
    return max(zip(starts, ends), key=lambda pair: pair[1] - pair[0])


# More of a row or column than this is white in the borders, even where they have
# print, and less in the palest chart.
MARGIN = 0.55


def without_sheet(rgb, valid):
    """Leaves out the blocks that are nothing but white."""
    step = 32
    height, width = (size // step * step for size in valid.shape)
    white = (rgb[:, :height, :width].min(axis=0) > 250) | ~valid[:height, :width]
    blank = white.reshape(height // step, step, width // step, step).all(axis=(1, 3))
    shown = numpy.zeros_like(valid)
    shown[:height, :width] = ~blank.repeat(step, axis=0).repeat(step, axis=1)
    return valid & shown


def neat_line(rgb, valid):
    """The chart without its white borders. North is up here, so the edges,
    which follow parallels and meridians, are straight."""
    white = (rgb.min(axis=0) > 250) & valid

    def share(axis, area):
        rows = slice(*area[0]), slice(*area[1])
        return white[rows].sum(axis=axis) / numpy.maximum(valid[rows].sum(axis=axis), 1)

    height, width = valid.shape
    area = [(0, height), (0, width)]
    for _ in range(3):  # each direction is clearer once the other is cut
        columns = longest(share(0, area) < MARGIN, width // 100)
        if columns is None:
            return None
        area[1] = (area[1][0] + int(columns[0]), area[1][0] + int(columns[1]) + 1)
        rows = longest(share(1, area) < MARGIN, height // 100)
        if rows is None:
            return None
        area[0] = (area[0][0] + int(rows[0]), area[0][0] + int(rows[1]) + 1)
    # The line itself and its labels are a few pixels wide.
    (top, bottom), (left, right) = area
    edge = 4
    return top + edge, bottom - edge, left + edge, right - edge


def tiles_of(rgb, valid, zoom, first_x, first_y):
    height, width = valid.shape
    for row in range(height // TILE):
        for column in range(width // TILE):
            part = slice(row * TILE, (row + 1) * TILE), slice(column * TILE, (column + 1) * TILE)
            shown = valid[part]
            if not shown.any():
                continue
            picture = Image.fromarray(numpy.moveaxis(rgb[(slice(None), *part)], 0, -1)).quantize(
                255, method=2, dither=0
            )
            indices = numpy.asarray(picture).copy()
            clear = {}
            if not shown.all():
                indices[~shown] = 255
                palette = picture.getpalette()[: 255 * 3]
                picture = Image.fromarray(indices, "P")
                picture.putpalette(palette + [0] * (768 - len(palette)))
                clear = {"transparency": 255}
            data = io.BytesIO()
            picture.save(data, "PNG", optimize=True, **clear)
            yield f"{zoom}/{(first_x + column) % 2**zoom}/{first_y + row}.png", data.getvalue()


def halved(rgb, valid):
    height, width = valid.shape
    weights = valid.reshape(height // 2, 2, width // 2, 2).sum(axis=(1, 3))
    small = numpy.empty((3, height // 2, width // 2), numpy.uint8)
    for band in range(3):
        total = (rgb[band] * valid).reshape(height // 2, 2, width // 2, 2).sum(axis=(1, 3), dtype=numpy.uint32)
        small[band] = total // numpy.maximum(weights, 1)
    return small, weights > 0


def tiles(source, loose):
    """Every tile of one chart file."""
    zoom = ZOOMS[0]
    pixel = WORLD / TILE / 2**zoom
    mercator, shift = MERCATOR, 0.0
    west, south, east, north = rasterio.warp.transform_bounds(source.crs, mercator, *source.bounds)
    if east - west > WORLD / 2.0:
        mercator, shift = PACIFIC, WORLD / 2.0
        west, south, east, north = rasterio.warp.transform_bounds(source.crs, mercator, *source.bounds)
    # Whole tiles of the smallest zoom, so that every halving comes out even.
    block = 2 ** (zoom - ZOOMS[-1])
    size = TILE * pixel
    first_x = int((west + shift + WORLD / 2.0) // size) // block * block
    first_y = int((WORLD / 2.0 - north) // size) // block * block
    across = (int((east + shift + WORLD / 2.0) // size) // block + 1) * block - first_x
    down = (int((WORLD / 2.0 - south) // size) // block + 1) * block - first_y
    origin = first_x * size - WORLD / 2.0 - shift, WORLD / 2.0 - first_y * size
    transform = rasterio.transform.from_origin(*origin, pixel, pixel)

    colors = expanded(source)
    alpha = numpy.full((1, source.height, source.width), 255, numpy.uint8)
    shape = down * TILE, across * TILE
    rgb = numpy.zeros((3, *shape), numpy.uint8)
    shown = numpy.zeros((1, *shape), numpy.uint8)
    common = {
        "src_transform": source.transform,
        "src_crs": source.crs,
        "dst_transform": transform,
        "dst_crs": mercator,
        "num_threads": 4,
    }
    rasterio.warp.reproject(colors, rgb, resampling=rasterio.warp.Resampling.average, **common)
    rasterio.warp.reproject(alpha, shown, resampling=rasterio.warp.Resampling.nearest, **common)
    valid = shown[0] > 0
    if loose:
        valid = without_sheet(rgb, valid)
    else:
        edges = neat_line(rgb, valid)
        if edges is None:
            raise RuntimeError("no chart found inside its borders")
        top, bottom, left, right = edges
        inside = numpy.zeros_like(valid)
        inside[top:bottom, left:right] = valid[top:bottom, left:right]
        valid = inside
    rows, columns = numpy.flatnonzero(valid.any(axis=1)), numpy.flatnonzero(valid.any(axis=0))
    top, bottom, left, right = rows[0], rows[-1] + 1, columns[0], columns[-1] + 1

    def degrees(row, column):
        x = origin[0] + column * pixel
        y = origin[1] - row * pixel
        return math.degrees(2.0 * math.atan(math.exp(2.0 * math.pi * y / WORLD)) - math.pi / 2.0), (x + shift) / WORLD * 360.0

    corners = [f"{value:.4f}" for value in (*degrees(bottom, left), *degrees(top, right))]
    pictures = []
    for level in ZOOMS:
        pictures.extend(tiles_of(rgb, valid, level, first_x >> (zoom - level), first_y >> (zoom - level)))
        if level != ZOOMS[-1]:
            rgb, valid = halved(rgb, valid)
    return corners, pictures


def dates(description):
    text = re.sub("<[^>]+>", " ", description)

    def find(name):
        found = re.search(name + r":\s*(\d{8})", text)
        return datetime.datetime.strptime(found.group(1), "%Y%m%d").date().isoformat() if found else ""

    return find("Beginning_Date"), find("Ending_Date")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=pathlib.Path)
    parser.add_argument("charts", nargs="+", type=pathlib.Path)
    options = parser.parse_args()
    options.out.mkdir(parents=True, exist_ok=True)
    failed = []
    for path in options.charts:
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                if not name.lower().endswith(".tif") or " SEC" not in name.upper():
                    continue
                title = pathlib.Path(name).stem
                title = title[: title.upper().rfind(" SEC")] + title[title.upper().rfind(" SEC") + 4 :]
                if title.strip() in SKIPPED:
                    continue
                description = next((other for other in archive.namelist() if other.lower() == name[:-4].lower() + ".htm"), None)
                begins, ends = dates(archive.read(description).decode("latin-1")) if description else ("", "")
                try:
                    with rasterio.io.MemoryFile(archive.read(name)) as file, file.open() as source:
                        corners, pictures = tiles(source, title.strip() in LOOSE)
                except Exception as error:  # one bad chart must not stop the rest
                    failed.append(f"{title}: {error}")
                    continue
                pack = options.out / f"sectional-{title.strip().replace(' ', '-')}.tar"
                packs.write(pack, [["pack", packs.FORMAT, "sectional", title.strip(), "", begins, ends], ["area", *corners]], pictures)
                print(f"{pack.name}: {' '.join(corners)}, {len(pictures)} tiles, {pack.stat().st_size >> 20} MB", flush=True)
    for failure in failed:
        print(f"::warning::Could not make {failure}")


if __name__ == "__main__":
    main()
