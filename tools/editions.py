"""Finds the FAA's current chart files and prints their addresses.

Usage: editions.py plates            the cycle, the list of charts, the zips
       editions.py sectionals PAGE   the date and the zips, from the FAA's page
Each prints the name of the edition on the first line. --day 2027-01-21 stands
in for today.
"""

import argparse
import datetime
import pathlib
import re
import sys

SERVER = "https://aeronav.faa.gov"
A_CYCLE = datetime.date(2026, 12, 24)  # they start every 28 days from here
CYCLE = datetime.timedelta(days=28)


def plates(day):
    begins = A_CYCLE + (day - A_CYCLE) // CYCLE * CYCLE
    ordinal = (begins - datetime.date(begins.year, 1, 1)) // CYCLE + 1
    cycle = f"{begins:%y}{ordinal:02}"
    return [
        cycle,
        f"{SERVER}/d-tpp/{cycle}/xml_data/d-tpp_Metafile.xml",
        *(f"{SERVER}/upload_313-d/terminal/DDTPP{part}_{begins:%y%m%d}.zip" for part in "ABCDE"),
    ]


def sectionals(day, page):
    editions = {}
    for address, date in re.findall(r'(https?://aeronav\.faa\.gov/visual/(\d\d-\d\d-\d{4})/sectional-files/[\w.-]+\.zip)', page):
        begins = datetime.datetime.strptime(date, "%m-%d-%Y").date()
        if begins <= day:
            editions.setdefault(begins, set()).add(address)
    if not editions:
        sys.exit("The FAA's page has no sectionals that are in effect. It may have changed.")
    newest = max(editions)
    return [newest.isoformat(), *sorted(editions[newest])]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--day", type=datetime.date.fromisoformat, default=datetime.datetime.now(datetime.timezone.utc).date())
    parser.add_argument("kind", choices=("plates", "sectionals"))
    parser.add_argument("page", nargs="?", type=pathlib.Path)
    options = parser.parse_args()
    found = plates(options.day) if options.kind == "plates" else sectionals(options.day, options.page.read_text("utf-8", "replace"))
    print("\n".join(found))


if __name__ == "__main__":
    main()
