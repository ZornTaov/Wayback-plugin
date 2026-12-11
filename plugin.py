#the Wayback plugin's own functions: run.py's command, built from the comic's settings, and whether the
#comic is complete. run.py keeps where it got to itself - the map, in the comic's .wayback folder, and the
#pages the comic holds - so nothing needs remembering here
import json
import os
import sys

PLUGIN = os.path.dirname(os.path.abspath(__file__))
#the staging folder of the run this process is making, which ended() is asked about after it: the updater
#hands build_command the folder but ended() only the settings, and one process runs one comic
staging_of_run = None


def build_command(settings, state, staging):
    global staging_of_run
    staging_of_run = staging
    given = settings.get("plugin") or {}
    command = [sys.executable, os.path.join(PLUGIN, "run.py"), settings["url"], "--output", staging]
    if given.get("wait"):
        command += ["--wait", str(given["wait"])]
    if given.get("cdx"):
        command += ["--cdx", str(given["cdx"])]
    if given.get("accept_gaps"):
        command.append("--accept-gaps")
    elements = library_elements()
    if elements:
        command += ["--elements", elements]
    for kind in ("image", "prev", "next", "first"):
        xpath = (given.get(kind + "_xpath") or "").strip()
        if xpath:
            command += ["--{0}-xpath".format(kind), xpath]
    return command


def library_elements():
    #the library's element_paths.json, found by the updater's own rule (MIRROR_ELEMENTS, then the config
    #folder), which this file can ask since it runs in the updater's process; None when there is none, or
    #when this runs anywhere comiclib is not, as the plugin's tests do
    try:
        from comiclib.paths import element_paths_file
    except ImportError:
        return None
    path = element_paths_file()
    return path if os.path.isfile(path) else None


def ended(settings, state, taken):
    #complete once run.py has handed over the last page of a settled map - asked only after a run that
    #finished, so everything it handed over has been taken in. a comic not yet mapped or fetched is not
    #complete; one this process did not run says nothing
    if staging_of_run is None:
        return None
    #run.py's map_path, written out again: this file runs in the updater's own python, which has none of
    #the packages run.py imports
    path = os.path.join(os.path.dirname(os.path.abspath(staging_of_run)), ".wayback", "map.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            return bool(json.load(f).get("fetched"))
    except (OSError, ValueError):
        return False
