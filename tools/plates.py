"""Makes one pack of FAA approach plates for each state.

The FAA puts the map projection of every instrument approach into its PDF. The
plugin gets a polynomial instead, which turns a position into a place on the
picture. Airport diagrams, departures and arrivals carry no projection.

Usage: plates.py --metafile d-tpp_Metafile.xml --pdfs FOLDER --out FOLDER [--states FL,GA]
"""

import argparse
import datetime
import math
import multiprocessing
import pathlib
import re
import sys
import xml.etree.ElementTree as ElementTree

import numpy
import pypdf
import pypdfium2

import packs

DPI = 250
COLORS = 16
# The FAA's codes, in the order the list shows them.
KINDS = {"IAP": "APR", "APD": "APT", "DP": "DEP", "ODP": "DEP", "STR": "STAR", "MIN": "MIN"}
ORDER = ["APR", "APT", "DEP", "STAR", "MIN"]


def written(name):
    """The FAA's capitals the way Garmin writes a name, such as Fort Pierce."""
    return re.sub(r"[A-Z]+('S\b)?", lambda word: word.group().capitalize(), clean(name).upper())


def number(name, text):
    return float(re.search(name + r'",\s*([-\d.]+)', text).group(1))


def lambert(wkt):
    """Turns degrees into the projection's own units, which are inches."""
    if "Lambert_Conformal_Conic" not in wkt:
        return None
    a = 6378137.0
    f = 1.0 / 298.2572221
    e = math.sqrt(2.0 * f - f * f)
    lat0, lon0, lat1, lat2 = (
        math.radians(number(name, wkt))
        for name in ("Latitude_Of_Origin", "Central_Meridian", "Standard_Parallel_1", "Standard_Parallel_2")
    )

    def m(lat):
        return math.cos(lat) / math.sqrt(1.0 - (e * math.sin(lat)) ** 2)

    def t(lat):
        s = e * math.sin(lat)
        return math.tan(math.pi / 4.0 - lat / 2.0) / ((1.0 - s) / (1.0 + s)) ** (e / 2.0)

    if abs(lat1 - lat2) < 1e-9:
        n = math.sin(lat1)
    else:
        n = (math.log(m(lat1)) - math.log(m(lat2))) / (math.log(t(lat1)) - math.log(t(lat2)))
    scale = a * m(lat1) / (n * t(lat1) ** n)
    rho0 = scale * t(lat0) ** n

    def project(lat, lon):
        rho = scale * t(math.radians(lat)) ** n
        theta = n * (math.radians(lon) - lon0)
        return rho * math.sin(theta), rho0 - rho * math.cos(theta)

    return project


def terms(u, v):
    return [1.0, u, v, u * v, u * u, v * v]


def georeference(page, width, height):
    """The middle of the chart and the polynomials for x and y in pixels from
    the top left, or None if the PDF has no projection."""
    viewports = page.get("/VP")
    if not viewports:
        return None
    viewport = viewports.get_object()[0].get_object()
    measure = viewport.get("/Measure")
    if not measure:
        return None
    measure = measure.get_object()
    left, bottom, right, top = (float(value) for value in viewport["/BBox"])
    places = [float(value) for value in measure["/GPTS"]]
    corners = [float(value) for value in measure["/LPTS"]]
    project = lambert(str(measure["/GCS"].get_object().get("/WKT", "")))
    if not project or len(places) != 8 or len(corners) != 8:
        return None

    # Four known corners give the scale, rotation and offset on the page.
    box = page.mediabox
    known, target = [], []
    for i in range(4):
        x, y = project(places[2 * i], places[2 * i + 1])
        known.append([x, y, 1.0])
        target.append(
            [
                (left + corners[2 * i] * (right - left) - float(box.left)) * width / float(box.width),
                (float(box.top) - bottom - corners[2 * i + 1] * (top - bottom)) * height / float(box.height),
            ]
        )
    affine, *_ = numpy.linalg.lstsq(numpy.array(known), numpy.array(target), rcond=None)
    error = numpy.abs(numpy.array(known) @ affine - numpy.array(target)).max()
    if error > 4.0:  # the PDF contradicts itself
        return None

    lat0 = sum(places[0::2]) / 4.0
    lon0 = sum(places[1::2]) / 4.0
    reach_lat = (max(places[0::2]) - min(places[0::2])) * 0.65
    reach_lon = (max(places[1::2]) - min(places[1::2])) * 0.65
    rows, pixels = [], []
    for u in numpy.linspace(-reach_lon, reach_lon, 9):
        for v in numpy.linspace(-reach_lat, reach_lat, 9):
            rows.append(terms(u, v))
            pixels.append(numpy.array([*project(lat0 + v, lon0 + u), 1.0]) @ affine)
    fit, *_ = numpy.linalg.lstsq(numpy.array(rows), numpy.array(pixels), rcond=None)
    if numpy.abs(numpy.array(rows) @ fit - numpy.array(pixels)).max() > 2.0:
        return None
    return lat0, lon0, fit[:, 0].tolist(), fit[:, 1].tolist()


def plan_view(image):
    """The part of an approach plate that is a map: the tallest space between
    the lines that cross the page. None if there is no such space."""
    dark = numpy.asarray(image.convert("L")) < 110
    height, width = dark.shape
    columns = numpy.flatnonzero(dark.sum(axis=0) > height * 0.5)
    if len(columns) < 2 or columns[-1] - columns[0] < width * 0.8:
        return None
    left, right = int(columns[0]), int(columns[-1])
    lines = numpy.flatnonzero(dark[:, left:right].mean(axis=1) > 0.6)
    if len(lines) < 2:
        return None
    spaces = numpy.diff(lines)
    largest = int(spaces.argmax())
    if spaces[largest] < height * 0.25:
        return None
    return left, int(lines[largest]), right, int(lines[largest + 1])


def crop_box(image, kind):
    """The page without its white margins and the dates printed up its sides.
    The books of minimums have their text elsewhere on the page."""
    width, height = image.size
    sides = (0, width) if kind == "MIN" else (round(width * 0.0387), round(width * 0.9606))
    dark = numpy.asarray(image.convert("L"))[:, slice(*sides)] < 200
    rows = numpy.flatnonzero(dark.any(axis=1))
    columns = numpy.flatnonzero(dark.any(axis=0))
    if len(rows) == 0:
        return 0, 0, width, height
    margin = 12
    if kind == "MIN":
        sides = max(int(columns[0]) - margin, 0), min(int(columns[-1]) + margin, width)
    return sides[0], max(int(rows[0]) - margin, 0), sides[1], min(int(rows[-1]) + margin, height)


def render(job):
    """One page as a picture, with what the index says about it."""
    path, page_number, kind = job
    try:
        document = pypdfium2.PdfDocument(path)
        image = document[page_number].render(scale=DPI / 72.0).to_pil().convert("RGB")
        document.close()
        place = []
        box = crop_box(image, kind)
        if kind == "APR":
            where = georeference(pypdf.PdfReader(path).pages[page_number], *image.size)
            view = plan_view(image)
            if where and view:
                lat0, lon0, x, y = where
                x[0] -= box[0]
                y[0] -= box[1]
                view = [view[0] - box[0], view[1] - box[1], view[2] - box[0], view[3] - box[1]]
                place = [*view, f"{lat0:.7f}", f"{lon0:.7f}", *(f"{value:.6f}" for value in [*x, *y])]
        image = image.crop(box)
        return job, image.size, place, packs.png(image, COLORS)
    except Exception as error:  # one bad file must not stop the rest
        return job, None, [str(error)], None


def pages_naming(path, cache):
    """Which pages of a regional book name each airport."""
    if path not in cache:
        pages = {}
        if path.exists():
            document = pypdfium2.PdfDocument(path)
            for number_ in range(len(document)):
                text = document[number_].get_textpage().get_text_range()
                for identifier in set(re.findall(r"\(([A-Z0-9]{3,4})\)", text)):
                    pages.setdefault(identifier, []).append(number_)
            document.close()
        cache[path] = pages
    return cache[path]


def date(text):
    return datetime.datetime.strptime(text.split()[-1], "%m/%d/%y").date().isoformat()


def clean(text):
    return " ".join((text or "").split())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metafile", required=True)
    parser.add_argument("--pdfs", required=True, type=pathlib.Path)
    parser.add_argument("--out", required=True, type=pathlib.Path)
    parser.add_argument("--states", default="", help="such as FL,GA; all of them if left out")
    options = parser.parse_args()
    options.out.mkdir(parents=True, exist_ok=True)
    wanted = {state for state in options.states.split(",") if state}
    root = ElementTree.parse(options.metafile).getroot()
    header = ["pack", packs.FORMAT, "plates"]
    dates = [root.get("cycle"), date(root.get("from_edate")), date(root.get("to_edate"))]
    books = {}
    missing = 0
    made = 0
    # The FAA's names keep their case on its server but not always in its zips.
    files = {path.name.upper(): path for path in options.pdfs.rglob("*") if path.suffix.upper() == ".PDF"}

    with multiprocessing.Pool() as pool:
        for state in root.iter("state_code"):
            code = state.get("ID")
            if wanted and code not in wanted:
                continue
            rows = [[*header, code, *dates]]
            entries = []
            for city in state.iter("city_name"):
                for airport in city.iter("airport_name"):
                    charts = []
                    identifier = airport.get("apt_ident")
                    for record in airport.iter("record"):
                        kind = KINDS.get(record.findtext("chart_code"))
                        name = clean(record.findtext("pdf_name"))
                        path = files.get(name.upper())
                        if not kind or record.findtext("useraction") == "D":
                            continue
                        if not path:
                            missing += 1
                            continue
                        title = clean(record.findtext("chart_name"))
                        if kind == "MIN":
                            pages = pages_naming(path, books).get(identifier, [])
                        else:
                            pages = [0]
                        for order, page in enumerate(pages):
                            suffix = f" ({order + 1} OF {len(pages)})" if len(pages) > 1 else ""
                            charts.append((ORDER.index(kind), kind, title + suffix, (str(path), page, kind)))
                    if charts:
                        icao = airport.get("icao_ident") or identifier
                        names = [written(airport.get("ID")), written(city.get("ID")), code]
                        entries.append((["airport", icao, identifier, *names], sorted(charts, key=lambda chart: chart[0])))

            pictures = {}
            jobs = {chart[3] for _, charts in entries for chart in charts}
            for job, size, place, data in pool.imap_unordered(render, sorted(jobs), chunksize=4):
                if data is None:
                    print(f"{job[0]}: {place[0]}", file=sys.stderr)
                    missing += 1
                    continue
                pictures[job] = (f"{pathlib.Path(job[0]).stem}-{job[1] + 1}.png", size, place, data)
            for airport, charts in entries:
                available = [chart for chart in charts if chart[3] in pictures]
                if available:
                    rows.append(airport)
                for _, kind, title, job in available:
                    file, size, place, _ = pictures[job]
                    rows.append(["chart", kind, title, file, *size, *place])
            if len(rows) > 1:
                pack = options.out / f"plates-{code}.tar"
                packs.write(pack, rows, sorted((file, data) for file, _, _, data in pictures.values()))
                made += len(pictures)
                placed = sum(1 for picture in pictures.values() if picture[2])
                print(f"{pack.name}: {len(pictures)} pictures, {placed} with positions, {pack.stat().st_size >> 20} MB")
    if missing:
        print(f"::warning::{missing} charts could not be made")  # GitHub shows such lines on the run's page
    if missing * 20 > made:
        sys.exit("Too many charts are missing to put these in use.")


if __name__ == "__main__":
    main()
