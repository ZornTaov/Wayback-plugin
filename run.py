#the Wayback plugin's program: a dead comic, from the Internet Archive's captures of it. given the Wayback
#address of the comic's newest page - with the moment of the capture in it, which every request is pinned
#to - it first maps the comic, walking back one page at a time (mapper.py), into a file beside the comic.
#the map is kept between runs, so a run stopped at its deadline carries on where it was the next time.
#exits 0 done, 1 bad arguments, 2 failed or shut out by archive.org for now, 130 stopped
import argparse
import os
import signal
import sys

import wayback
from mapper import Map, Mapper, report

MAP_NAME = ".wayback-map.json"


def stopped(*_):
    raise KeyboardInterrupt


def parse(argv):
    parser = argparse.ArgumentParser(description="Map and fetch a dead comic from the Wayback Machine.")
    parser.add_argument("url", help="the Wayback address of the comic's newest page, "
                                    "https://web.archive.org/web/<moment>/<the page's address>")
    parser.add_argument("--output", help="the folder to write pages into; the map goes in the folder above it")
    parser.add_argument("--map", dest="map_path", help="where the map is kept, if not beside the comic")
    parser.add_argument("--map-only", action="store_true", help="make the map and say what it holds, nothing more")
    parser.add_argument("--wait", type=float, default=5.0, help="seconds between requests (5)")
    #the tests' own Wayback, on a port of the machine they run on
    parser.add_argument("--archive", default=wayback.ARCHIVE, help=argparse.SUPPRESS)
    for kind in ("image", "prev", "next", "first"):
        parser.add_argument("--{0}-xpath".format(kind), dest=kind, action="append", metavar="XPATH",
                            help="where the {0} is on a page, in place of the shipped paths; "
                                 "given more than once, tried in order".format(
                                     "comic's picture" if kind == "image" else kind + " link"))
    args = parser.parse_args(argv)
    if not args.output and not args.map_path:
        parser.error("give --output, or --map with --map-only")
    if not args.map_only and not args.output:
        parser.error("--output is needed unless the run is --map-only")
    return args


def main(argv=None):
    try:
        args = parse(argv)
    except SystemExit as stop:
        #argparse's own 2 would read as a failed fetch
        return 1 if stop.code else 0
    landed = wayback.split_capture(args.url)
    if not landed:
        print("ERROR: {0} is not a Wayback address. Open the comic's newest page on web.archive.org, pick a "
              "capture from before the site went, and give the address it shows, "
              "https://web.archive.org/web/<moment>/<page>.".format(args.url), flush=True)
        return 1
    stamp, start = landed
    path = args.map_path or os.path.join(os.path.dirname(os.path.abspath(args.output)), MAP_NAME)
    paths = {kind: getattr(args, kind) for kind in ("image", "prev", "next", "first") if getattr(args, kind)}
    signal.signal(signal.SIGTERM, stopped)
    machine = wayback.Wayback(stamp, wait=args.wait, base=args.archive)
    try:
        the_map = Map.load(path, start, stamp)
        if the_map.end is None:
            print("Mapping {0} as captured near {1}, a page at a time ...".format(start, stamp), flush=True)
            Mapper(machine, the_map, paths).run()
        print(report(the_map), flush=True)
        return 0
    except KeyboardInterrupt:
        print("Stopped; the map so far is kept, and the next run carries on from it.", flush=True)
        return 130
    except wayback.Blocked as error:
        print("archive.org is refusing requests for now ({0}); the next run carries on from where this one "
              "stopped.".format(error), flush=True)
        return 2


if __name__ == "__main__":
    sys.exit(main())
